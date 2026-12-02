"""v2.1 fidelity: the owner-described processes (2026-11-18).

Swipe to finish is the departure; sequencing sits between induct end and pick
& stage; the regular break plan; induct fast start; flow balance with the
induct loaders (smalls first / slow down / stop a belt); the NC flexi belt and
cage; aisles of two facing zones with 2–3 aisles per stower; trip tracking
from the announced ETA only.
"""

from app.agents.station_ops.detectors import detect_risks
from app.agents.station_ops.mitigations import reflexes_for
from app.simulation.station_ops.model import (
    NC_LINE,
    SMALL_SIZES,
    Intervention,
    StationOpsTwin,
)
from app.simulation.station_ops.plan import build_preset
from app.simulation.station_ops.snapshot import build_snapshot
from app.simulation.station_ops.tracking import trip_tracking


def _twin(preset="normal_day", seed=2, **kw) -> StationOpsTwin:
    return StationOpsTwin(build_preset(preset, seed), **kw)


# --- schedule: breaks, fast start, sequencing ---------------------------------------


def test_regular_break_plan_and_belt_run_time():
    c = build_preset("normal_day", 2)
    br = [(b.start_minute, b.minutes, b.paid) for b in c.settings.breaks]
    assert br == [(330, 30, False), (510, 30, True)]  # 05:30–06:00 unpaid, 08:30–09:00 paid
    assert c.settings.fast_start_minutes == 7
    tw = StationOpsTwin(c)
    total = tw.belt_run_minutes(c.induct.start_minute, c.induct_end_minute)
    assert total == c.induct_end_minute - c.induct.start_minute - 7 - 60


def test_induct_fast_start_counts_belts_inducting_within_seven_minutes():
    tw = _twin()
    tw.run_until(tw.config.induct.start_minute + 30)
    fs = tw.fast_start()
    assert fs["total"] == len(tw.induct_lines())
    for row in fs["lines"]:
        assert row["status"] in ("met", "missed")
        if row["status"] == "met":
            assert row["minutes_after_start"] <= 7
    # force every belt to start slowly: fast start is missed everywhere
    cfg = build_preset("normal_day", 2)
    cfg.induct.fast_start_slow_rate = 1.0
    slow = StationOpsTwin(cfg)
    slow.run_until(cfg.induct.start_minute + 30)
    assert slow.fast_start()["met"] == 0
    snap = build_snapshot(slow, 0)
    assert snap.metrics["induct_fast_start"].value == 0


def test_sequencing_closes_induct_before_pick_and_stage():
    tw = _twin()
    c = tw.config
    assert tw.induct_end == (c.cycle.pick_start_minute - c.cycle.sequencing_minutes) * 60
    tw.run_until(c.induct_end_minute + 1)
    assert tw.induct_closed and not tw.pick_started
    assert tw.sequencing_requested_at == tw.induct_end
    tw.run_until(c.cycle.pick_start_minute + 1)
    assert tw.pick_started and tw.sequenced_at == tw.cutoff
    # nothing is inducted for the cycle after sequencing was requested
    assert all(t <= tw.induct_end for t in tw._inducted_times)


def test_extending_the_cut_delays_sequencing_and_pick_together():
    tw = _twin()
    tw.run_until(300)
    rec = tw.apply(Intervention(kind="extend_cutoff", amount=20))
    assert "sequencing" in rec["effect"]
    assert tw.cutoff - tw.induct_end == tw.config.cycle.sequencing_minutes * 60
    tw.run_until(tw.induct_end / 60 + 1)
    late = tw.apply(Intervention(kind="extend_cutoff", amount=10))
    assert late["effect"].startswith("no-op")


# --- swipe to finish = departure ----------------------------------------------------


def _forgetful(route_idx: int = 0):
    cfg = build_preset("normal_day", 2)
    cfg.driver_overrides = {route_idx: {"forget_swipe": True, "swipe_chase_s": 50 * 60.0}}
    return StationOpsTwin(cfg)


def test_route_departs_only_at_swipe_to_finish_and_is_late_after_its_wave():
    tw = _forgetful(0)
    r = tw.routes[0]
    while r.left_at is None and tw.now_minute < 900:
        tw.run_until(tw.now_minute + 1)
    assert r.left_at is not None and r.carts_scanned >= max(1, r.carts)
    assert r.departed_at is None and r.status == "staged" and r.swipe_pending
    # the packages physically left (deliveries happen) even though the route is "staged"
    assert any(tw.pkgs[i].status == "on_road" for i in r.packages)
    tw.run_until(tw.now_minute + 55)
    assert r.departed_at is not None and r.departed_at - r.left_at >= 50 * 60 - 1
    assert r.departed_at > r.planned_depart  # swiped after the wave ended → late
    snap = build_snapshot(tw, 0)
    row = next(x for x in snap.routes if x["route_id"] == r.route_id)
    assert row["depart_late_minutes"] > 0


def test_unswiped_van_wakes_agents_and_a_reminder_gets_the_swipe_in_time():
    tw = _forgetful(0)
    r = tw.routes[0]
    while r.left_at is None and tw.now_minute < 900:
        tw.run_until(tw.now_minute + 1)
    tw.urgent = False
    tw.run_until(tw.now_minute + 1.5)
    assert tw.urgent  # the dispatch screen shows carts scanned, no swipe
    risks = [x for x in detect_risks(tw, build_snapshot(tw, 0)) if x.risk_type == "pending_swipe"]
    assert risks and r.route_id in risks[0].evidence["routes"]
    for iv in reflexes_for(risks[0], tw, source="agent_autopilot"):
        tw.apply(iv)
    assert r.swipe_reminded_at is not None
    tw.run_until(tw.now_minute + tw.config.dispatch.swipe_reminder_minutes + 0.5)
    assert r.departed_at is not None and not r.swipe_pending


def test_swipe_compliance_and_otd_follow_the_wave_window():
    tw = _twin()
    tw.run_to_end()
    tw.run_until(tw.now_minute + 90)
    snap = build_snapshot(tw, 0)
    tol = tw.config.dispatch.otd_tolerance_minutes * 60
    left = [r for r in tw.routes if r.left_at is not None]
    ok = sum(
        1 for r in left if r.departed_at is not None and r.departed_at <= r.planned_depart + tol
    )
    assert snap.metrics["swipe_compliance"].value == ok / len(left)
    for r in tw.routes:
        assert r.planned_depart - r.wave_start == tw.config.dispatch.wave_minutes * 60


# --- flow balance with the induct loaders ---------------------------------------------


def test_load_more_smalls_moves_smalls_ahead_and_returns_to_regular():
    tw = _twin()
    tw.run_until(240)
    rec = tw.apply(Intervention(kind="induct_mix", target="smalls"))
    assert "smalls" in rec["effect"] and tw.induct_mix == "smalls"
    hi = list(tw.induct_q.hi)
    assert hi and all(tw.pkgs[i].size in SMALL_SIZES or tw.pkgs[i].reworked for i in hi[:50])
    again = tw.apply(Intervention(kind="induct_mix", target="smalls"))
    assert again["effect"].startswith("no-op")
    back = tw.apply(Intervention(kind="induct_mix", target="regular"))
    assert "regular" in back["effect"] and tw.induct_mix == "regular"
    assert [f["action"] for f in tw.flow_actions] == ["smalls_first", "regular_mix"]


def test_smalls_first_raises_packages_per_hour():
    def inducted(with_mix: bool) -> int:
        tw = _twin()
        tw.run_until(200)
        if with_mix:
            tw.apply(Intervention(kind="induct_mix", target="smalls"))
        before = tw.counters["inducted"]
        tw.run_until(260)
        return tw.counters["inducted"] - before

    assert inducted(True) > inducted(False)


def test_slow_loaders_and_stopping_a_belt_cost_induct_time():
    tw = _twin()
    tw.run_until(240)
    rec = tw.apply(Intervention(kind="pace_induct", target="slow"))
    assert tw.induct_pace < 1 and "slow" in rec["effect"]
    stops = tw.gap_stops[2]
    belt = tw.apply(Intervention(kind="pause_belt", target="2", amount=15))
    assert "downtime stop" in belt["effect"]
    assert tw.line_down(2) == "paused" and tw.gap_stops[2] == stops + 1
    assert tw.paused_minutes[2] == 15 + tw.config.sizes.belt_restart_minutes
    tw.apply(Intervention(kind="pace_induct", target="normal"))
    assert tw.induct_pace == 1.0


def test_induct_behind_stow_detector_and_flow_restored_reflex():
    tw = _twin()
    tw.run_until(240)
    tw.induct_mix = "smalls"
    tw._wip_samples = []
    snap = build_snapshot(tw, 0)
    restored = [r for r in detect_risks(tw, snap) if r.risk_type == "flow_balance_restored"]
    wip = snap.stow["wip_minutes"]
    if wip >= tw.config.settings.stow_wip_lower_min:
        assert restored
        ivs = reflexes_for(restored[0], tw, source="agent_autopilot")
        assert any(iv.kind == "induct_mix" and iv.target == "regular" for iv in ivs)


# --- non-conveyables, aisles, stowers --------------------------------------------------------


def test_non_conveyables_go_through_the_nc_belt_cage_and_manual_stow():
    tw = _twin()
    tw.run_until(tw.config.induct_end_minute - 5)
    nc = [p for p in tw.pkgs if not p.conveyable and p.inducted_at is not None]
    assert nc
    assert all(p.size == "HEAVY_BULKY_NON_CON" for p in nc)
    assert all(p.line == NC_LINE for p in nc if tw._nc_staffed())
    # re-inducts (a misdivert caught at stow) count again, as with every induct
    assert tw.counters["inducted_nc"] >= len(nc)
    assert not any(not p.conveyable for p in tw.pkgs if p.line and tw.is_automated(p.line))
    stowed = [p for p in nc if p.stowed_at is not None]
    assert stowed and all(
        tw.assocs[[a.login for a in tw.assocs].index(p.stowed_by)].role in ("nc_stow", "pick")
        for p in stowed[:20]
    )


def test_layout_two_facing_zones_per_aisle_and_two_to_three_aisles_per_stower():
    tw = _twin()
    assert tw.zone_aisle["B1"] == tw.zone_aisle["B2"] == "B1-B2"
    assert tw.zone_aisle["A25"] == "A25-A26"
    assert tw.zone_side["B35"] == "B35–B68" and tw.zone_side["B34"] == "B1–B34"
    for r in tw.routes:
        zone, slot = r.zone.split("-")
        assert tw.zone_aisle[zone] == r.aisle and slot[0].isdigit()
    tw.run_until(200)
    tw._assign_stowers()
    lo, hi = tw.config.stow.aisles_per_stower
    sizes = {len(v) for v in tw.stow_assignment.values()}
    assert sizes and all(lo <= n <= hi for n in sizes)
    assert tw.resolve_aisle("b19") == tw.resolve_aisle("B20-3C") == "B19-B20"


# --- trip tracking ------------------------------------------------------------------------


def test_trip_tracking_follows_the_announced_eta_not_the_true_delay():
    tw = _twin("ferry_disruption", 2)
    tw.run_until(100)
    plan = next(
        p for p in tw.config.linehauls if p.via_ferry and p.revisions and p.delay_minutes > 0
    )
    t = trip_tracking(tw, plan.trip_id)
    known = plan.known_delay(100)
    assert known < plan.delay_minutes  # the truth is still hidden
    assert t["known_delay_minutes"] == known
    assert t["legs"][0]["mode"] == "ferry" and t["legs"][0]["from"] == plan.origin
    assert t["status"] in ("Pending depart", "In-Transit", "Waiting for sailing", "On ferry")
    assert t["map"]["places"] and t["position"] is not None
    assert trip_tracking(tw, "LH-NOPE") is None


# --- agent autonomy: driver / DSP messages need no approval -----------------------------


def test_advise_mode_sends_driver_messages_without_approval_and_holds_the_rest():
    from app.agents.station_ops.loop import StationOpsAgentLoop
    from app.agents.station_ops.mitigations import AUTONOMOUS_KINDS

    tw = _forgetful(0)
    loop = StationOpsAgentLoop("advise", futures=1)
    m, nxt = 60.0, 60.0
    while not tw.done and m < 1000:
        tw.run_until(m)
        if m >= nxt or tw.urgent:
            tw.urgent = False
            loop.step(tw, build_snapshot(tw, 0))
            nxt = m + 15
        m += 1
    sent = [a for a in tw.applied if a["source"] == "agent_autonomous"]
    assert sent and {a["kind"] for a in sent} <= AUTONOMOUS_KINDS
    assert tw.routes[0].swipe_reminded_at is not None  # reminded without approval
    # nothing else was applied by the agents without a person approving it
    assert not [
        a
        for a in tw.applied
        if a["source"].startswith("agent") and a["source"] != "agent_autonomous"
    ]
    pending = [a for a in loop.actions if a.status == "pending"]
    assert all(
        i.kind not in AUTONOMOUS_KINDS for a in pending for i in a.chosen_interventions
    )
