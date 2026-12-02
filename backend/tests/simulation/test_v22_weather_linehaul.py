"""v2.2: linehaul trip details (stops with arrival / dock / departure, trip
details) and weather updates & forecast connected to the linehauls.

Weather is a synthetic, seeded forecast: deterministic, public (agents may
read it), never derived from the twin's hidden truth, and it never changes a
trip's announced ETA. Its delay risk is a prediction from a proposed heuristic.
"""

from app.agents.station_ops.detectors import detect_risks
from app.agents.station_ops.mitigations import reflexes_for
from app.simulation.station_ops.config import Disruption
from app.simulation.station_ops.model import StationOpsTwin, clock
from app.simulation.station_ops.plan import CROSSDOCK_DWELL_MINUTES, build_preset
from app.simulation.station_ops.snapshot import build_snapshot
from app.simulation.station_ops.tracking import trip_tracking, trips_overview
from app.simulation.station_ops.weather import (
    WAVE_DISRUPTION_M,
    conditions_at,
    systems,
    weather_view,
)


def _twin(preset="normal_day", seed=3, minute=150) -> StationOpsTwin:
    tw = StationOpsTwin(build_preset(preset, seed))
    tw.run_until(minute)
    return tw


# --- weather model ------------------------------------------------------------------


def test_weather_is_deterministic_per_seed():
    a, b = _twin("pitch_day"), _twin("pitch_day")
    assert weather_view(a) == weather_view(b)
    c = _twin("pitch_day", seed=4)
    assert [(s.lat0, s.lon0) for s in systems(a)] != [(s.lat0, s.lon0) for s in systems(c)]


def test_weather_scenario_places_a_gale_over_the_delayed_crossing():
    tw = _twin("ferry_disruption")
    w = weather_view(tw)
    assert any(s.kind == "gale" for s in systems(tw))
    worst = max(x["worst"]["wave_m"] for x in w["crossings"])
    assert worst >= WAVE_DISRUPTION_M
    assert any(x["worst"]["sailing_risk"] == "Disruption likely" for x in w["crossings"])
    assert w["warnings"] and w["warnings"][0]["severity"] == 3


def test_background_weather_never_reaches_sailing_disruption():
    """Only a scenario about weather brings a gale; a normal day's background
    weather stays below the (proposed) sailing-disruption threshold."""
    for seed in range(1, 9):
        tw = _twin("normal_day", seed=seed, minute=0)
        assert not any(s.kind == "gale" for s in systems(tw))
        for m in range(-300, 2400, 60):
            for x in ((53.33, -5.41), (52.12, -5.66)):
                c = conditions_at(tw, x[0], x[1], m, sea=True)
                assert c["wave_m"] < WAVE_DISRUPTION_M, (seed, m, c)


def test_delivery_weather_disruption_is_shown_only_once_it_happens():
    cfg = build_preset("normal_day", 3)
    cfg.disruptions = [Disruption(kind="weather", at_minute=800, magnitude=2.5)]
    tw = StationOpsTwin(cfg)
    tw.run_until(790)
    assert not any(s.observed for s in systems(tw))
    tw.run_until(805)
    obs = [s for s in systems(tw) if s.observed]
    assert obs and obs[0].kind == "heavy_rain"
    st = weather_view(tw)["station"]["now"]
    assert st["observed"] and st["severity"] >= 2


def test_weather_view_shape():
    w = weather_view(_twin("pitch_day"), hours=12)
    assert [s["offset_h"] for s in w["steps"]] == [0, 3, 6, 9, 12]
    assert len(w["station"]["hourly"]) == 12
    assert {x["crossing"] for x in w["crossings"]} == {"PORT-X1 → PORT-Y1", "PORT-X2 → PORT-Y2"}
    assert w["thresholds"]["provenance"] == "proposed"
    assert "not a live forecast" in w["note"]


# --- trips: stops, details, weather -----------------------------------------------


def test_stop_details_arrival_dock_departure_load():
    tw = _twin("pitch_day")
    for t in trips_overview(tw, "today"):
        d = trip_tracking(tw, t["trip_id"])
        assert len(d["stops"]) == len(d["legs"]) + 1
        for s in d["stops"]:
            for k in ("arrival", "departure"):
                x = s[k]
                assert x["kind"] in ("actual", "eta")
                assert (x["source"] is None) == (x["kind"] == "eta")
            assert s["load"]["packages"] >= 0
            assert s["weather"]["kind"] in ("observed", "forecast")
        last = d["stops"][-1]
        assert last["code"] == "STATION"
        assert last["handling"] in ("Live unload", "Drop trailer (waits in yard)")
        if d["status"] in ("In Yard", "Unloading", "Arrived"):
            assert last["arrival"]["kind"] == "actual" and last["arrival"]["source"] == "Y"
        assert last["load"]["packages"] == d["volume"]
        assert d["details"]["facility_sequence"] == "->".join(s["code"] for s in d["stops"])
        assert d["details"]["provenance"] == "synthetic"
        if d["via_ferry"]:
            assert d["stops"][0]["handling"].startswith("Ferry check-in")
            assert "Customs declaration (synthetic)" in d["details"]["documents"]


def test_crossdock_stop_dwells_for_a_live_load():
    tw = _twin("normal_day", minute=0)
    found = False
    for p in tw.config.linehauls:
        if len(p.legs) == 2 and not p.via_ferry:
            assert p.legs[1]["planned_depart"] - p.legs[0]["planned_arrive"] == (
                CROSSDOCK_DWELL_MINUTES
            )
            assert p.legs[-1]["planned_arrive"] == p.planned_arrival_minute
            d = trip_tracking(tw, p.trip_id)
            assert d["stops"][1]["handling"] == "Live load"
            assert d["stops"][1]["dock"]["trailer_ready"] is not None
            found = True
    assert found


def test_weather_never_changes_the_announced_eta():
    tw = _twin("pitch_day")
    for p in tw.config.linehauls:
        d = trip_tracking(tw, p.trip_id)
        assert d["eta"] == clock(p.planned_arrival_minute + p.known_delay(tw.now_minute))


def test_trip_alerts_carry_weather_sea_state_and_delay_reason():
    tw = _twin("pitch_day")
    ferry = [t for t in trips_overview(tw, "today") if t["via_ferry"] and t["weather_risk"]]
    assert ferry
    kinds = {a["kind"] for t in ferry for a in t["alerts"]}
    assert {"sea_state", "delay"} <= kinds
    for t in ferry:
        assert t["weather_risk"]["evidence"] == "prediction"
        assert t["weather_risk"]["provenance"] == "proposed"
        assert all(
            a["evidence"] in ("observation", "calculated", "prediction") for a in t["alerts"]
        )
    assert any("(FERRY_WEATHER)" in a["text"] for t in ferry for a in t["alerts"])


def test_tomorrow_trips_have_stops_and_details():
    tw = _twin("pitch_day", minute=900)
    rows = trips_overview(tw, "tomorrow")
    assert rows
    d = trip_tracking(tw, rows[0]["trip_id"])
    assert (
        d["day"] == "tomorrow" and d["stops"] and d["details"]["transport_plan"].startswith("TP-")
    )


# --- agents -------------------------------------------------------------------------


def test_inbound_agent_watches_trips_with_weather_risk():
    tw = _twin("pitch_day")
    risks = [
        r for r in detect_risks(tw, build_snapshot(tw, 0)) if r.risk_type == "linehaul_weather_risk"
    ]
    assert len(risks) == 1
    r = risks[0]
    assert r.agent == "inbound" and r.category.value == "prediction"
    ivs = reflexes_for(r, tw, source="agent_autopilot")
    assert ivs and all(i.kind == "watch_trip" for i in ivs)
    assert {i.target for i in ivs} == set(r.evidence["trips"])
    # once watched, the trips are not raised again
    tw.watch |= set(r.evidence["trips"])
    again = [
        x for x in detect_risks(tw, build_snapshot(tw, 0)) if x.risk_type == "linehaul_weather_risk"
    ]
    assert not again


def test_no_weather_risk_on_a_calm_normal_day_at_sort_start():
    tw = _twin("normal_day", seed=3)
    risks = detect_risks(tw, build_snapshot(tw, 0))
    assert not [
        r for r in risks if r.risk_type == "linehaul_weather_risk" and r.severity == "warning"
    ]
