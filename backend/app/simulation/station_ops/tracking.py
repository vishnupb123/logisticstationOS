"""Trip tracking (v2.1): every truckfile trip's journey — facility sequence,
stop timeline, current status and position — on a real basemap carrying
fictional facilities.

Driven by the truckfile: today's trips come from the day's linehaul plan
(the truckfile the day was simulated from); tomorrow's trips from the
close-out truckfile, which keeps changing as revisions land. Both are laid out
from each trip's legs plus the delay the station *knows* — the latest revealed
ETA revision for today, the last ferry check / pushed revision for tomorrow —
never the twin's hidden truth. A ferry delay is shown as waiting at the
departure port; a road delay as a longer stop at the origin. Once today's
trailer is in the yard the twin's own events take over.

Geography: real coordinates in the Irish Sea region (owner choice,
2026-11-18) so the page can sit on an OpenStreetMap basemap. Every facility is
fictional — a code and a generic label placed near a real town or ferry port —
and the station is deliberately not at any real site's address. Legs are drawn
as straight lines; there is no live tracking feed.
"""

from __future__ import annotations

import hashlib
from typing import TYPE_CHECKING

from app.simulation.station_ops.model import clock

if TYPE_CHECKING:  # pragma: no cover
    from app.simulation.station_ops.model import StationOpsTwin

#: Fictional facilities at real coordinates (lat, lon). Ports X are on the
#: British side of real ferry crossings, ports Y on the Irish side.
PLACES: dict[str, dict] = {
    "STATION": {
        "lat": 53.715,
        "lon": -6.353,
        "type": "Delivery station",
        "label": "NOVA-1 (fictional)",
    },
    "HUB-N1": {"lat": 54.597, "lon": -5.930, "type": "Sort centre", "label": "North hub 1"},
    "HUB-N2": {"lat": 54.180, "lon": -6.340, "type": "Sort centre", "label": "North hub 2"},
    "HUB-E1": {"lat": 53.430, "lon": -6.240, "type": "Sort centre", "label": "East hub"},
    "XDOCK-W1": {"lat": 53.423, "lon": -7.940, "type": "Cross-dock", "label": "West cross-dock"},
    "XDOCK-C1": {
        "lat": 53.652,
        "lon": -6.681,
        "type": "Cross-dock",
        "label": "Central cross-dock 1",
    },
    "XDOCK-C2": {
        "lat": 53.158,
        "lon": -6.910,
        "type": "Cross-dock",
        "label": "Central cross-dock 2",
    },
    "PORT-X1": {"lat": 53.312, "lon": -4.633, "type": "Ferry port", "label": "Ferry port X1"},
    "PORT-Y1": {"lat": 53.347, "lon": -6.195, "type": "Ferry port", "label": "Ferry port Y1"},
    "PORT-X2": {"lat": 51.996, "lon": -4.977, "type": "Ferry port", "label": "Ferry port X2"},
    "PORT-Y2": {"lat": 52.252, "lon": -6.338, "type": "Ferry port", "label": "Ferry port Y2"},
}
ATTRIBUTION = "Basemap © OpenStreetMap contributors. Facilities, trips and times are fictional."


def _place(code: str) -> dict:
    p = PLACES.get(code) or PLACES["STATION"]
    return {"code": code, **p}


def _lerp(a: dict, b: dict, f: float) -> tuple[float, float]:
    f = max(0.0, min(1.0, f))
    return (a["lat"] + (b["lat"] - a["lat"]) * f, a["lon"] + (b["lon"] - a["lon"]) * f)


def _legs(raw: list[dict], via_ferry: bool, known_delay: float) -> list[dict]:
    """Planned legs shifted by the known delay: a ferry delay holds the trailer
    at the departure port; a road delay holds it at the origin."""
    legs = [dict(x) for x in raw]
    shift_from = 0
    if via_ferry:
        shift_from = next((i for i, x in enumerate(legs) if x["mode"] == "ferry"), 0)
    for i, x in enumerate(legs):
        shift = known_delay if i >= shift_from else 0.0
        x["expected_depart"] = x["planned_depart"] + shift
        x["expected_arrive"] = x["planned_arrive"] + shift
    return legs


def _journey(
    legs: list[dict], now: float, done: str = "Arriving"
) -> tuple[str, str | None, tuple[float, float] | None]:
    for i, leg in enumerate(legs):
        a, b = _place(leg["from"]), _place(leg["to"])
        if now < leg["expected_depart"]:
            if i == 0:
                return "Pending Depart", a["code"], (a["lat"], a["lon"])
            waiting = "Waiting for sailing" if leg["mode"] == "ferry" else "Stopped"
            return waiting, a["code"], (a["lat"], a["lon"])
        if now < leg["expected_arrive"]:
            span = max(1.0, leg["expected_arrive"] - leg["expected_depart"])
            f = (now - leg["expected_depart"]) / span
            status = "On ferry" if leg["mode"] == "ferry" else "In-Transit"
            return status, f"{a['code']} → {b['code']}", _lerp(a, b, f)
    last = _place(legs[-1]["to"]) if legs else _place("STATION")
    return done, last["code"], (last["lat"], last["lon"])


def _timeline(legs: list[dict], now: float, fmt) -> list[dict]:
    events: list[dict] = []
    for i, leg in enumerate(legs):
        dep, arr = leg["expected_depart"], leg["expected_arrive"]
        if i > 0:
            prev_arr = legs[i - 1]["expected_arrive"]
            if prev_arr <= now:
                events.append(
                    {
                        "minute": prev_arr,
                        "clock": fmt(prev_arr),
                        "event": "Waiting for sailing" if leg["mode"] == "ferry" else "Stopped",
                        "place": leg["from"],
                        "duration_minutes": round(max(0.0, min(dep, now) - prev_arr)),
                    }
                )
        if dep <= now:
            events.append(
                {
                    "minute": dep,
                    "clock": fmt(dep),
                    "event": "Sailed" if leg["mode"] == "ferry" else "Departed",
                    "place": leg["from"],
                    "duration_minutes": None,
                }
            )
        if arr <= now and leg["to"] != "STATION":
            events.append(
                {
                    "minute": arr,
                    "clock": fmt(arr),
                    "event": "Landed" if leg["mode"] == "ferry" else "Arrived",
                    "place": leg["to"],
                    "duration_minutes": None,
                }
            )
    return events


def _trip_rows(tw: StationOpsTwin) -> list[dict]:
    """Normalised truckfile trips: today's (day 0) and tomorrow's (day 1)."""
    now = tw.now_minute
    rows = []
    for i, p in enumerate(tw.config.linehauls):
        rows.append(
            {
                "day": "today",
                "idx": i,
                "trip_id": p.trip_id,
                "origin": p.origin,
                "via_ferry": p.via_ferry,
                "sailing": p.ferry_sailing,
                "planned_arrival": p.planned_arrival_minute,
                "volume": p.volume,
                "legs": p.legs,
                "known_delay": p.known_delay(now),
                "delay_reason": p.delay_reason if p.known_delay(now) else None,
                "revisions": sum(1 for r in p.revisions if r.reveal_minute <= now),
                "cancelled": p.cancelled,
                "operator_type": p.operator_type,
                "tractor": p.tractor,
                "trailer": p.trailer,
                "now": now,
                "fmt": clock,
            }
        )
    co = getattr(tw, "closeout", None)
    for t in getattr(co, "trips", []) or []:
        # tomorrow's clock: minute m of tomorrow is m + 1440 on today's clock
        rows.append(
            {
                "day": "tomorrow",
                "idx": None,
                "trip_id": t["trip_id"],
                "origin": t["origin"],
                "via_ferry": t["via_ferry"],
                "sailing": t.get("sailing"),
                "planned_arrival": t["planned_arrival"],
                "volume": t["known_volume"],
                "legs": t.get("legs") or [],
                "known_delay": t["known_delay"],
                "delay_reason": "ferry check / truckfile revision" if t["known_delay"] else None,
                "revisions": int(bool(t.get("last_checked"))),
                "cancelled": t["known_cancelled"],
                "operator_type": t.get("operator_type"),
                "tractor": t.get("tractor"),
                "trailer": t.get("trailer"),
                "now": now - 1440,
                "fmt": lambda m: clock(m + 1440),
            }
        )
    return rows


def _h(*parts) -> float:
    """Deterministic 0..1 from the parts (display-only synthetic attributes)."""
    d = hashlib.sha256(":".join(str(p) for p in parts).encode()).digest()
    return int.from_bytes(d[:6], "big") / float(1 << 48)


def _hx(n: int, *parts) -> str:
    return hashlib.sha256(":".join(str(p) for p in parts).encode()).hexdigest()[:n].upper()


def _dur(minutes: float) -> str:
    m = round(abs(minutes))
    d, rem = divmod(m, 1440)
    h, mm = divmod(rem, 60)
    if d:
        return f"{d}d {h}h"
    if h:
        return f"{h}h {mm}m" if mm else f"{h}h"
    return f"{mm}m"


def _delta_text(delta: float | None) -> str | None:
    if delta is None:
        return None
    if abs(delta) < 5:
        return "on time"
    return f"{_dur(delta)} {'late' if delta > 0 else 'early'}"


#: Delay reason -> short reason code shown on the alert (synthetic vocabulary).
_REASON_CODES = (
    ("weather", "FERRY_WEATHER"),
    ("congestion", "PORT_CONGESTION"),
    ("vessel", "VESSEL_SWAP"),
    ("breakdown", "VESSEL_BREAKDOWN"),
    ("revision", "TRUCKFILE_REVISION"),
    ("traffic", "TRAFFIC"),
)


def _reason_code(reason: str | None) -> str:
    r = (reason or "").lower()
    return next((code for k, code in _REASON_CODES if k in r), "DELAY_REPORTED")


#: Dwell before departing a trip's first stop (proposed site-profile shape).
ORIGIN_LOAD_MINUTES = 75
PORT_CHECKIN_MINUTES = 90


def _time(sched: float | None, value: float | None, now: float, fmt, source: str | None) -> dict:
    """One arrival/departure: actual once it has happened, else ETA."""
    if value is None:
        value = sched
    happened = value is not None and value <= now
    delta = (value - sched) if (value is not None and sched is not None) else None
    return {
        "scheduled": fmt(sched) if sched is not None else None,
        "value": fmt(value) if value is not None else None,
        "kind": "actual" if happened else "eta",
        "source": source if happened else None,
        "delta_minutes": round(delta) if delta is not None else None,
        "delta_text": _delta_text(delta),
    }


def _assets(row: dict) -> dict:
    """Ferry booking and the tractor(s) on the trip — synthetic, stable per trip."""
    tid = row["trip_id"]
    accompanied = (not row["via_ferry"]) or _h(tid, "booking") < 0.5
    collect = None if accompanied else f"TR-{_hx(4, tid, 'collect')}"
    return {"accompanied": accompanied, "collect_tractor": collect}


def _stops(tw: StationOpsTwin, row: dict, legs: list[dict], trip, now: float, fmt) -> list[dict]:
    from app.simulation.station_ops.weather import conditions_at

    tid = row["trip_id"]
    seq = [x["from"] for x in legs] + ([legs[-1]["to"]] if legs else [])
    assets = _assets(row)
    volume = int(row["volume"] or 0)
    has_xdock = any(_place(c)["type"] == "Cross-dock" for c in seq[1:-1])
    origin_share = 0.65 + 0.15 * _h(tid, "share") if has_xdock else 1.0
    kg = 1.6 + _h(tid, "kg")
    m3 = 0.009 + 0.005 * _h(tid, "m3")
    induct_start = tw.config.induct.start_minute + (0 if row["day"] == "today" else 0)
    on_board = 0
    offset = 0.0 if row["day"] == "today" else 1440.0
    out = []
    for k, code in enumerate(seq):
        p = _place(code)
        first, last = k == 0, k == len(seq) - 1
        ptype = p["type"]
        src = "M" if _h(tid, k, "src") < 0.12 else "A"
        # arrival
        if first:
            dwell = PORT_CHECKIN_MINUTES if ptype == "Ferry port" else ORIGIN_LOAD_MINUTES
            arr_s = legs[0]["planned_depart"] - dwell
            arr_v = arr_s
        else:
            arr_s, arr_v = legs[k - 1]["planned_arrive"], legs[k - 1]["expected_arrive"]
        if last and trip is not None and trip.yard_at is not None:
            arr_v, src_arr = trip.yard_at / 60, "Y"
        else:
            src_arr = "Y" if last else src
        # departure
        if not last:
            dep_s, dep_v = legs[k]["planned_depart"], legs[k]["expected_depart"]
        else:
            dep_s = max(arr_s, induct_start) + 120
            dep_v = (
                (trip.unloaded_at / 60 + 15) if (trip is not None and trip.unloaded_at) else None
            )
            if dep_v is None:
                dep_v = max(arr_v, induct_start) + 120
        # dock / handling
        dock = None
        if ptype == "Ferry port":
            handling = "Ferry check-in" if not last and legs[k]["mode"] == "ferry" else "Disembark"
            if handling == "Disembark" and not assets["accompanied"]:
                handling = "Disembark · trailer collected"
            elif handling == "Ferry check-in" and not assets["accompanied"]:
                handling = "Ferry check-in · trailer dropped (unaccompanied)"
        elif last:
            drop = arr_s < induct_start - 30
            handling = "Drop trailer (waits in yard)" if drop else "Live unload"
            started = trip.arrived_at / 60 if (trip is not None and trip.arrived_at) else None
            finished = trip.unloaded_at / 60 if (trip is not None and trip.unloaded_at) else None
            dock = {
                "scheduled_start": fmt(max(arr_s, induct_start)),
                "scheduled_finish": fmt(max(arr_s, induct_start) + 60),
                "started": fmt(started) if started is not None else None,
                "finished": fmt(finished) if finished is not None else None,
                "started_delta": _delta_text(started - max(arr_s, induct_start))
                if started is not None
                else None,
                "trailer_ready": None,
                "door": trip.door if trip is not None else None,
            }
        else:
            handling = "Live load"
            ds = arr_s + 10 if not first else dep_s - ORIGIN_LOAD_MINUTES + 5
            df = dep_s - 10
            dv = dep_v - dep_s  # a held trailer finishes loading on time
            dock = {
                "scheduled_start": fmt(ds),
                "scheduled_finish": fmt(df),
                "started": fmt(ds) if ds <= now else None,
                "finished": fmt(df) if df <= now else None,
                "started_delta": "on time" if ds <= now else None,
                "trailer_ready": fmt(df),
                "door": None,
                "held_minutes": round(dv) if dv >= 5 else 0,
            }
        # load on board when the trailer leaves this stop
        if first:
            on_board = round(volume * origin_share)
        elif ptype == "Cross-dock":
            on_board = volume
        if last:
            load = {
                "packages": volume,
                "weight_kg": round(volume * kg),
                "volume_m3": round(volume * m3, 1),
            }
        else:
            load = {
                "packages": on_board,
                "weight_kg": round(on_board * kg),
                "volume_m3": round(on_board * m3, 1),
            }
        # tractor at this stop (unaccompanied ferry: a different tractor collects)
        ferry_seen = any(x["mode"] == "ferry" for x in legs[:k])
        tractor = row["tractor"]
        if not assets["accompanied"] and ferry_seen:
            tractor = assets["collect_tractor"]
        wx_at = arr_v if arr_v is not None else arr_s
        wx = conditions_at(tw, p["lat"], p["lon"], wx_at + offset, sea=False)
        out.append(
            {
                "seq": k + 1,
                "code": code,
                "label": p["label"],
                "type": ptype,
                "lat": p["lat"],
                "lon": p["lon"],
                # kept for the compact list
                "planned": fmt(dep_s if not last else arr_s),
                "expected": fmt(dep_v if not last else arr_v),
                "arrival": _time(arr_s, arr_v, now, fmt, src_arr),
                "departure": _time(dep_s, dep_v, now, fmt, src),
                "handling": handling,
                "dock": dock,
                "tractor": tractor,
                "trailer": row["trailer"],
                "load": load,
                "weather": {
                    "at": fmt(wx_at),
                    "kind": "observed" if wx_at <= now else "forecast",
                    "condition": wx["condition"],
                    "severity": wx["severity"],
                    "wind_kph": wx["wind_kph"],
                    "gust_kph": wx["gust_kph"],
                    "rain_mm_h": wx["rain_mm_h"],
                    "temp_c": wx["temp_c"],
                },
                "state": "completed"
                if (dep_v is not None and dep_v <= now and not last)
                or (last and arr_v is not None and arr_v <= now)
                else "current"
                if arr_v is not None and arr_v <= now
                else "upcoming",
            }
        )
    return out


def _details(row: dict, seq: list[str], cancelled: bool) -> dict:
    tid = row["trip_id"]
    assets = _assets(row)
    kinds = ("Contracted (dedicated)", "Contracted (network)", "Spot (load board)")
    ctype = kinds[int(_h(tid, "ctype") * len(kinds))]
    team = row["operator_type"] == "team" and assets["accompanied"]
    drivers = [f"DRV-{_hx(4, tid, 'drv', i)}" for i in range(2 if team else 1)]
    docs = ["CMR consignment note"]
    if row["via_ferry"]:
        docs += ["Ferry booking", "Customs declaration (synthetic)"]
    return {
        "contract_type": ctype,
        "contract_id": f"C-{_hx(7, tid, 'contract')}",
        "carrier": f"CARRIER-{int(_h(tid, 'carrier') * 12) + 1:02d}",
        "carrier_group": "Brokerage" if ctype.startswith("Spot") else "Asset carrier",
        "tender_status": "Cancelled" if cancelled else "Accepted",
        "operator_type": "Team driver" if team else "Single driver",
        "transport_plan": f"TP-{int(_h(tid, 'tp') * 9e6) + 1_000_000}",
        "lane": f"{row['origin']}->STATION",
        "facility_sequence": "->".join(seq),
        "ferry_booking": None
        if not row["via_ferry"]
        else (
            "Accompanied (driver sails)"
            if assets["accompanied"]
            else "Unaccompanied — detached trailer"
        ),
        "drivers": drivers,
        "manifest_requests": max(1, int(_h(tid, "manifest") * 8) + 1),
        "documents": docs,
        "total_cost": None,
        "provenance": "synthetic",
    }


def _distance_km(legs: list[dict]) -> float:
    from app.simulation.station_ops.weather import haversine_km

    km = 0.0
    for x in legs:
        a, b = _place(x["from"]), _place(x["to"])
        d = haversine_km((a["lat"], a["lon"]), (b["lat"], b["lon"]))
        km += d * (1.0 if x["mode"] == "ferry" else 1.25)  # road winds; ferry ≈ straight
    return km


def _track(tw: StationOpsTwin, row: dict, *, with_weather: bool = True) -> dict:  # noqa: C901
    from app.simulation.station_ops.weather import route_weather

    now, fmt = row["now"], row["fmt"]
    legs = _legs(row["legs"], row["via_ferry"], row["known_delay"])
    trip = tw.trips[row["idx"]] if row["idx"] is not None else None
    if row["cancelled"]:
        status, where, pos = "Cancelled", None, None
    elif trip is not None and trip.yard_at is not None:
        status = {"in_yard": "In Yard", "unloading": "Unloading", "arrived": "Arrived"}.get(
            trip.status, "In Yard"
        )
        st = PLACES["STATION"]
        where, pos = "STATION", (st["lat"], st["lon"])
    elif legs:
        # tomorrow's evening trailers park in the yard for tomorrow's sort
        status, where, pos = _journey(legs, now, "In Yard" if trip is None else "Arriving")
    else:
        status, where, pos = "Pending Depart", row["origin"], None
    events = _timeline(legs, now, fmt) if status != "Cancelled" else []
    if trip is not None:
        for t, label in (
            (trip.yard_at, "Arrived at station (in yard)"),
            (trip.arrived_at, f"At door {trip.door} — unloading (sequence {trip.sequence})"),
            (trip.unloaded_at, "Unloaded"),
        ):
            if t is not None:
                events.append(
                    {
                        "minute": t / 60,
                        "clock": clock(t / 60),
                        "event": label,
                        "place": "STATION",
                        "duration_minutes": None,
                    }
                )
    events.sort(key=lambda e: e["minute"])
    seq = [x["from"] for x in legs] + ([legs[-1]["to"]] if legs else [])
    stops = _stops(tw, row, legs, trip, now, fmt) if legs else []
    eta = row["planned_arrival"] + row["known_delay"]
    induct_end = tw.config.induct_end_minute
    # weather along the remaining route (forecast at the time the trip gets there)
    offset = 0.0 if row["day"] == "today" else 1440.0
    in_motion = status not in ("Cancelled", "In Yard", "Unloading", "Arrived")
    wx = (
        route_weather(tw, legs, now, pos, clock_fn=fmt, offset=offset)
        if with_weather and in_motion and legs
        else {"alerts": [], "risk": None, "worst": None, "segments": []}
    )
    issues = []
    alerts: list[dict] = list(wx["alerts"])
    nxt = next((s for s in stops if s["state"] != "completed"), None)
    if row["known_delay"] > 0:
        issues.append(
            {
                "kind": "late",
                "detail": f"Running {row['known_delay']:.0f} min late"
                + (f" — {row['delay_reason']}" if row["delay_reason"] else ""),
                "revisions": row["revisions"],
            }
        )
        # the first stop the trip will reach late (a ferry delay lands at the far port)
        late = next(
            (
                x
                for x in stops
                if x["state"] != "completed"
                and x["arrival"]["kind"] == "eta"
                and (x["arrival"]["delta_minutes"] or 0) > 0
            ),
            None,
        )
        at = late["code"] if late else (nxt["code"] if nxt else "STATION")
        alerts.append(
            {
                "kind": "delay",
                "severity": 2 if row["known_delay"] >= 60 else 1,
                "text": f"{at} arrival delayed ({_reason_code(row['delay_reason'])})",
                "evidence": "observation",
            }
        )
    if row["cancelled"]:
        issues.append(
            {
                "kind": "cancelled",
                "detail": "Trip cancelled on the truckfile",
                "revisions": row["revisions"],
            }
        )
        alerts.append(
            {
                "kind": "cancelled",
                "severity": 3,
                "text": "Trip cancelled on the truckfile",
                "evidence": "observation",
            }
        )
    after_cut = not row["cancelled"] and in_motion and eta > induct_end
    if after_cut:
        alerts.append(
            {
                "kind": "needed_by",
                "severity": 2,
                "text": f"ETA {fmt(eta)} is after induct end {fmt(induct_end)}",
                "evidence": "calculated",
            }
        )
    if wx["risk"]:
        issues.append(
            {
                "kind": "weather",
                "detail": f"Weather risk: {wx['risk']['text']} (prediction)",
                "revisions": 0,
            }
        )
    first_arr = stops[0]["arrival"] if stops else None
    total = (
        legs[-1]["planned_arrive"]
        - (
            legs[0]["planned_depart"]
            - (PORT_CHECKIN_MINUTES if row["via_ferry"] else ORIGIN_LOAD_MINUTES)
        )
        if legs
        else 0
    )
    upcoming = [s for s in stops if s["state"] != "completed"][:2]
    return {
        "trip_id": row["trip_id"],
        "day": row["day"],
        "origin": row["origin"],
        "origin_label": _place(row["origin"])["label"],
        "status": status,
        "location": where,
        "position": {"lat": round(pos[0], 5), "lon": round(pos[1], 5)} if pos else None,
        "via_ferry": row["via_ferry"],
        "ferry_sailing": row["sailing"],
        # an unaccompanied ferry booking: a single driver collects the trailer
        "operator_type": "single" if not _assets(row)["accompanied"] else row["operator_type"],
        "tractor": row["tractor"],
        "trailer": row["trailer"],
        "detached_trailer": not _assets(row)["accompanied"],
        "volume": row["volume"],
        "containers": len(tw.trip_containers[row["idx"]]) if row["idx"] is not None else None,
        "planned_arrival": fmt(row["planned_arrival"]),
        "eta": fmt(eta),
        "known_delay_minutes": row["known_delay"],
        "needed_by": {
            "clock": fmt(induct_end),
            "label": "Induct end",
            "at_risk": after_cut,
            "provenance": "proposed",
        },
        "distance_km": round(_distance_km(legs)),
        "duration": _dur(total),
        "first_stop": first_arr["scheduled"] if first_arr else None,
        "next_stops": [
            {
                "seq": s["seq"],
                "code": s["code"],
                "arrival": s["arrival"],
            }
            for s in upcoming
        ],
        "watched": row["trip_id"] in tw.watch,
        "door": trip.door if trip else None,
        "unload_sequence": trip.sequence if trip else None,
        "legs": [
            {
                "from": x["from"],
                "to": x["to"],
                "mode": x["mode"],
                "planned_depart": fmt(x["planned_depart"]),
                "planned_arrive": fmt(x["planned_arrive"]),
                "expected_depart": fmt(x["expected_depart"]),
                "expected_arrive": fmt(x["expected_arrive"]),
                "km": round(_distance_km([x])),
                "path": [
                    [_place(x["from"])["lat"], _place(x["from"])["lon"]],
                    [_place(x["to"])["lat"], _place(x["to"])["lon"]],
                ],
            }
            for x in legs
        ],
        "stops": stops,
        "timeline": events,
        "issues": issues,
        "alerts": sorted(alerts, key=lambda a: -a["severity"]),
        "weather": {"risk": wx["risk"], "worst": wx["worst"], "alerts": wx["alerts"]},
        "weather_risk": wx["risk"],
        "facility_sequence": "->".join(seq),
        "leg_modes": [x["mode"] for x in legs],
        "details": _details(row, seq, row["cancelled"]),
        "note": "Real basemap with fictional facilities and trips. Progress follows the trip's "
        "announced ETA on the truckfile (latest revision the station knows) — not a live "
        "tracking feed. Weather is a synthetic forecast; its delay risk is a prediction.",
    }


def map_places() -> dict:
    return {
        "places": [{"code": k, **v} for k, v in PLACES.items()],
        "center": {"lat": 53.45, "lon": -5.9},
        "zoom": 7,
        "attribution": ATTRIBUTION,
        "tiles": "https://tile.openstreetmap.org/{z}/{x}/{y}.png",
    }


def trip_tracking(tw: StationOpsTwin, trip_id: str) -> dict | None:
    row = next((r for r in _trip_rows(tw) if r["trip_id"] == trip_id), None)
    if row is None:
        return None
    out = _track(tw, row)
    out["map"] = map_places()
    return out


def trips_overview(tw: StationOpsTwin, day: str = "today") -> list[dict]:
    """Trips on the truckfile with status, position, next stops and alerts —
    the trip cards beside the map."""
    keep = (
        "trip_id",
        "day",
        "origin",
        "status",
        "location",
        "position",
        "eta",
        "planned_arrival",
        "known_delay_minutes",
        "via_ferry",
        "volume",
        "alerts",
        "next_stops",
        "distance_km",
        "duration",
        "needed_by",
        "detached_trailer",
        "ferry_sailing",
        "tractor",
        "trailer",
        "watched",
        "facility_sequence",
        "weather_risk",
        "leg_modes",
    )
    out = []
    for row in _trip_rows(tw):
        if day != "all" and row["day"] != day:
            continue
        t = _track(tw, row)
        out.append(
            {k: t[k] for k in keep}
            | {
                "legs": [x["path"] for x in t["legs"]],
            }
        )
    return out
