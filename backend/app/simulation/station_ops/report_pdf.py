"""The shift report as a downloadable PDF (v2.4).

Written to be read by someone who was not on the floor: every number says
what it means, whether it met its target, and why it came out that way.
Sections: summary in words → every metric with its target and meaning →
the day in volumes → inbound → sort & stow (incl. dwell / missing parcels)
→ pick, stage & dispatch → DEA and OTD causes → decisions (agents, floor
instructions, work items) → people → the PM shift (trucks, GTDR, chores,
handover) → tomorrow → glossary. Simulated station, synthetic data.
"""

from __future__ import annotations

import io
from collections import Counter
from typing import TYPE_CHECKING

from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.platypus import KeepTogether, Paragraph, SimpleDocTemplate, Spacer

from app.simulation.station_ops.plan_pdf import MUTED, _styles, _table

if TYPE_CHECKING:  # pragma: no cover
    from app.simulation.station_ops.model import StationOpsTwin

#: key → (label, what it means, higher is better?) — plain language for the report
METRICS: dict[str, tuple[str, str, bool | None]] = {
    "dea": ("DEA", "Share of today's planned parcels delivered as expected", True),
    "otd": ("OTD", "Share of routes that left (swiped to finish) within their wave", True),
    "timely_staged": ("Timely staged", "Routes staged by their stage-by time", True),
    "sort_compliance": ("Sort compliance", "Parcels sorted to the right place first time", True),
    "scan_compliance": ("Scan compliance", "Parcels with every custody scan", True),
    "stow_wip_compliance": (
        "Stow WIP compliance",
        "15-min intervals where stow WIP stayed inside its band",
        True,
    ),
    "stow_wip_minutes": ("Stow WIP (now)", "Minutes of stow work waiting in hampers", None),
    "induct_fph": ("Induct rate (now)", "Parcels inducted per hour (rolling 10 min)", True),
    "stow_fph": ("Stow rate (now)", "Parcels stowed per hour", True),
    "total_volume": ("Total volume", "Parcels that arrived for today's cycle", None),
    "lost_hours": ("Lost hours", "Belt time lost to gaps between parcels", False),
    "induct_downtime_dpmo": (
        "Induct downtime DPMO",
        "Belt gaps per million parcels (defect rate)",
        False,
    ),
    "missed_induct": ("Missed induct", "Parcels that fell off / missed the belt", False),
    "induct_dwell": ("Induct dwell", "Parcels neither inducted nor stowed for 60+ min", False),
    "pending_reinduct": ("Pending re-induct", "Marked for re-induct, still waiting", False),
    "misdivert_dpmo": ("Misdivert DPMO", "Parcels diverted to the wrong place", False),
    "network_missorts": ("Network missorts", "Parcels for another station / carrier", False),
    "induct_fast_start": ("Induct fast start", "Lines that inducted within 7 min of start", True),
    "fsaf_dpmo": ("FSAF DPMO", "Wrong-bag scans by stowers (caught, re-scanned)", False),
    "spot_check_dpmo": ("Spot-check DPMO", "Defects found by stow spot checks", False),
    "hv_custody_compliance": ("HV custody", "High-value parcels with full custody", True),
    "swipe_compliance": ("Swipe compliance", "Drivers who swiped to finish on time", True),
    "rts_rate": ("Return-to-station rate", "Parcels brought back undelivered", False),
    "units_per_labor_hour": ("Units per labour hour", "Parcels per associate hour", True),
}


def _fmt(v, unit: str) -> str:
    if v is None:
        return "—"
    if unit == "ratio":
        return f"{v * 100:.1f} %"
    if unit == "hours":
        return f"{v:,.1f} h"
    if unit == "minutes":
        return f"{v:,.1f} min"
    if unit == "per_hour":
        return f"{v:,.0f} /h"
    return f"{v:,.0f}"


def _verdict(m: dict, better: bool | None) -> str:
    v, t, tmax = m.get("value"), m.get("target"), m.get("target_max")
    if v is None or t is None or better is None:
        return "—"
    if tmax is not None:
        ok = t <= v <= tmax
    else:
        ok = v >= t if better else v <= t
    return "<font color='#22702f'>met</font>" if ok else "<font color='#a8261b'>missed</font>"


def shift_report_pdf(tw: StationOpsTwin, report: dict, snapshot: dict) -> bytes:
    st = _styles()
    buf = io.BytesIO()
    W = A4[0] - 30 * mm
    sess = report["session"]
    co = tw.closeout
    doc = SimpleDocTemplate(
        buf,
        pagesize=A4,
        leftMargin=15 * mm,
        rightMargin=15 * mm,
        topMargin=14 * mm,
        bottomMargin=16 * mm,
        title=f"Shift report {sess.get('ofd_date')}",
        author="StationOS (simulated station)",
    )
    mets = snapshot["metrics"]
    k = tw.counters
    s: list = []
    s.append(
        Paragraph("STATIONOS · SHIFT REPORT · SIMULATED STATION, SYNTHETIC DATA", st["kicker"])
    )
    s.append(
        Paragraph(f"Shift report — {sess.get('ofd_date')} (day {sess.get('day', 1)})", st["h1"])
    )
    state = (
        "day complete"
        if tw.day_complete
        else ("departures complete" if tw.done else f"in progress at {snapshot['clock']}")
    )
    s.append(
        Paragraph(
            f"Scenario {str(sess.get('preset', '')).replace('_', ' ')} · seed {sess.get('seed')} · "
            f"{state} · agents: {sess.get('mode', '—')}",
            st["base"],
        )
    )

    # --- 1. summary in words --------------------------------------------------------------
    s.append(Paragraph("1. The day in brief", st["h2"]))
    dea, otd = mets.get("dea", {}), mets.get("otd", {})
    met = [
        METRICS[key][0]
        for key in METRICS
        if key in mets and "met" in _verdict(mets[key], METRICS[key][2])
    ]
    missed = [
        METRICS[key][0]
        for key in METRICS
        if key in mets and "missed" in _verdict(mets[key], METRICS[key][2])
    ]
    lines = [
        f"<b>DEA {_fmt(dea.get('value'), 'ratio')}</b> (target {_fmt(dea.get('target'), 'ratio')})"
        f" — {report['dea']['headline']}",
        f"<b>OTD {_fmt(otd.get('value'), 'ratio')}</b> (target {_fmt(otd.get('target'), 'ratio')})"
        f" — {report['otd']['headline']}",
        f"{k['arrived']:,} parcels arrived, {k['inducted']:,} inducted, {k['stowed']:,} stowed, "
        f"{k['picked']:,} picked; {sum(1 for r in tw.routes if r.departed_at is not None)} of "
        f"{len(tw.routes)} routes departed.",
        f"Targets met: {', '.join(met) or 'none'}. Missed: {', '.join(missed) or 'none'}.",
    ]
    dv = tw.dwell.view()["summary"]
    if dv["flagged"]:
        lines.append(
            f"{dv['flagged']} parcel(s) went missing in the stow buffer (60+ min): {dv['found']} "
            f"found by a bag search ({dv['found_first_search']} on the first search), "
            f"{dv['left_with_wrong_route']} left in another route's bag."
        )
    for line in lines:
        s.append(Paragraph(f"• {line}", st["base"]))

    # --- 2. every metric ----------------------------------------------------------------------
    s.append(Paragraph("2. Every metric, its target and what it means", st["h2"]))
    rows = [["Metric", "Value", "Target", "Result", "What it means"]]
    for key, (label, meaning, better) in METRICS.items():
        m = mets.get(key)
        if not m:
            continue
        tgt = m.get("target")
        tt = _fmt(tgt, m["unit"])
        if m.get("target_max") is not None:
            tt = f"{_fmt(tgt, m['unit'])}–{_fmt(m['target_max'], m['unit'])}"
        rows.append([label, _fmt(m["value"], m["unit"]), tt, _verdict(m, better), meaning])
    s.append(_table(rows, [W * x for x in (0.2, 0.13, 0.13, 0.09, 0.45)], st=st))
    s.append(
        Paragraph(
            "Targets are the twin's configured targets (some documented, some proposed). "
            "“Now” metrics are the value at the moment the report was made.",
            st["small"],
        )
    )

    # --- 3. volumes ---------------------------------------------------------------------------
    st_count = Counter(p.status for p in tw.pkgs)
    s.append(Paragraph("3. The day in volumes", st["h2"]))
    s.append(
        _table(
            [
                ["Step", "Parcels", "Meaning"],
                ["Arrived", f"{k['arrived']:,}", "Unloaded from today's linehauls"],
                ["Inducted", f"{k['inducted']:,}", "Labelled and put on a belt"],
                ["Stowed", f"{k['stowed']:,}", "Scanned into the right bag"],
                ["Picked", f"{k['picked']:,}", "Taken from the bag for a route"],
                ["Delivered", f"{sum(1 for p in tw.pkgs if p.delivered):,}", "By the driver"],
                ["Rolled over", f"{st_count['rolled_over']:,}", "Missed the cycle → tomorrow"],
                ["Moved to next cycle", f"{k['next_cycle']:,}", "Late, by a cycle change"],
                [
                    "Left behind",
                    f"{st_count['left_behind'] + st_count['cluster_transfer']:,}",
                    "Not on the van (missort, bag not loaded) — swept or scrubbed",
                ],
                ["Wrong route", f"{st_count['wrong_route']:,}", "Slipped into another bag"],
                ["Network missorts", f"{len(tw.network_missorts):,}", "For another station"],
            ],
            [W * 0.25, W * 0.15, W * 0.6],
            st=st,
        )
    )

    # --- 4. inbound ----------------------------------------------------------------------------
    s.append(Paragraph("4. Inbound — linehauls", st["h2"]))
    rows = [["Trip", "Origin", "Planned", "Arrived", "Delay", "Parcels", "Door", "Note"]]
    for plan, trip in zip(tw.config.linehauls, tw.trips, strict=False):
        arr = trip.arrived_at / 60 if trip.arrived_at is not None else None
        rows.append(
            [
                plan.trip_id,
                plan.origin,
                _clock(plan.planned_arrival_minute),
                _clock(arr) if arr is not None else trip.status.replace("_", " "),
                f"+{arr - plan.planned_arrival_minute:.0f} min"
                if arr is not None and arr > plan.planned_arrival_minute + 1
                else "—",
                f"{plan.volume:,}",
                trip.door or "—",
                (plan.delay_reason or ("ferry" if plan.via_ferry else ""))
                + (" · after pick start" if arr is not None and arr * 60 > tw.cutoff else ""),
            ]
        )
    s.append(_table(rows, [W * x for x in (0.13, 0.13, 0.1, 0.1, 0.1, 0.1, 0.07, 0.27)], st=st))

    # --- 5. sort & stow -------------------------------------------------------------------------
    s.append(Paragraph("5. Sort &amp; stow", st["h2"]))
    wi = tw.wip_intervals
    ok = sum(1 for x in wi if x["ok"])
    s.append(
        _table(
            [
                ["Item", "Value", "Meaning"],
                [
                    "Stow WIP intervals in band",
                    f"{ok} / {len(wi)}",
                    "15-min intervals with WIP inside the band (too low = loaders slow, "
                    "too high = stowers behind)",
                ],
                ["Stower FSAF", f"{k['stower_fsaf']:,}", "Wrong bag scanned, caught, re-scanned"],
                ["Spot checks", f"{k['spot_checks']:,} ({k['spot_defects']} defects)", "Audits"],
                ["Jackpot", f"{k['jackpot']:,}", "Full bay / full aisle → problem solve"],
                ["Problems resolved", f"{k['problems_resolved']:,}", "By problem solvers"],
                [
                    "Stow buffered → missing",
                    f"{dv['flagged']} ({dv['found']} found)",
                    "Not stowed 60 min after dropping into the hamper",
                ],
            ],
            [W * 0.25, W * 0.2, W * 0.55],
            st=st,
        )
    )
    if tw.dwell.items:
        s.append(Spacer(1, 3))
        s.append(
            Paragraph(
                "<b>Missing parcels</b> (bag search guided by the hamper cluster)", st["base"]
            )
        )
        s.append(
            _table(
                [["Id", "Parcel", "Aisle", "In hamper", "Flagged", "Searches", "Outcome"]]
                + [
                    [
                        r["id"],
                        r["tracking_id"],
                        r["aisle"],
                        r["hamper_clock"],
                        r["flagged_clock"],
                        len(r["searches"]),
                        r["resolution"] or r["status"].replace("_", " "),
                    ]
                    for r in tw.dwell.items[:40]
                ],
                [W * x for x in (0.09, 0.17, 0.08, 0.1, 0.1, 0.09, 0.37)],
                st=st,
            )
        )

    # --- 6. pick, stage, dispatch ------------------------------------------------------------
    s.append(Paragraph("6. Pick, stage &amp; dispatch", st["h2"]))
    waves = sorted({r.wave for r in tw.routes})
    rows = [["Wave", "Routes", "Staged on time", "Left on time", "Misstaged", "Not attempted"]]
    for w in waves:
        rs = [r for r in tw.routes if r.wave == w]
        rows.append(
            [
                w,
                len(rs),
                sum(1 for r in rs if r.staged_at is not None and r.staged_at <= r.stage_by),
                sum(
                    1
                    for r in rs
                    if r.departed_at is not None and r.departed_at <= r.planned_depart + 1
                ),
                sum(1 for r in rs if r.misstaged_at),
                sum(r.not_attempted for r in rs),
            ]
        )
    s.append(_table(rows, [W / 6] * 6, st=st))
    d = tw.drivers
    s.append(
        Paragraph(
            f"Drivers: {sum(1 for x in d if x.no_show)} no-show(s), "
            f"{k['vsa_grounded']} van(s) grounded at the safety check, "
            f"{k['swipe_chased']} driver(s) chased to swipe to finish.",
            st["base"],
        )
    )

    # --- 7. DEA / OTD causes ---------------------------------------------------------------
    for key in ("dea", "otd"):
        a = report[key]
        block = [
            Paragraph(f"7{'ab'[key == 'otd']}. {a['title']}", st["h2"]),
            Paragraph(a["headline"], st["base"]),
        ]
        for sec in a["sections"]:
            block.append(Paragraph(f"<b>{sec['title']}</b>", st["base"]))
            for line in sec["lines"]:
                block.append(Paragraph(f"• {line}", st["base"]))
        s.append(KeepTogether(block[:6]))
        s.extend(block[6:])

    # --- 8. decisions ---------------------------------------------------------------------------
    s.append(Paragraph("8. Decisions — what the agents and people did", st["h2"]))
    applied = [x for x in tw.applied if x["kind"] != "inject_disruption"]
    src = Counter(
        "agents (automatic)"
        if str(x["source"]).startswith("agent_autonomous")
        else "agents (approved / autopilot)"
        if str(x["source"]).startswith("agent")
        else "floor (done on the floor)"
        if str(x["source"]).startswith("floor")
        else "people"
        for x in applied
    )
    s.append(
        Paragraph(
            f"{len(applied)} action(s) applied: "
            + ", ".join(f"{n} by {who}" for who, n in src.items())
            + ".",
            st["base"],
        )
    )
    rows = [["Time", "Action", "By", "Effect"]]
    for x in applied[-45:]:
        rows.append([x["clock"], x["kind"].replace("_", " "), x["source"], x["effect"]])
    s.append(_table(rows, [W * 0.08, W * 0.2, W * 0.2, W * 0.52], st=st))
    fv = tw.floor_tasks.view()["summary"]
    wis = report["work_items"]
    s.append(
        Paragraph(
            f"Floor instructions: {fv['done']} done ({fv['effect_seen']} effect seen, "
            f"{fv['effect_not_seen']} not seen), {fv['expired']} expired, {fv['to_do']} open. "
            f"Work items: {wis['completed_today']} completed, {wis['expired_today']} expired, "
            f"{wis['pending']} pending ({wis['high_priority']} high priority).",
            st["base"],
        )
    )

    # --- 9. people -----------------------------------------------------------------------------
    s.append(Paragraph("9. People", st["h2"]))
    present = [a for a in tw.assocs if a.present]
    by_role = Counter(a.home_role for a in present)
    s.append(
        _table(
            [["", *[r.replace("_", " ") for r in by_role]], ["On the floor", *by_role.values()]],
            [W / (len(by_role) + 1)] * (len(by_role) + 1),
            st=st,
        )
    )
    s.append(
        Paragraph(
            f"{len(present)} associates present, {sum(1 for a in tw.assocs if not a.present)} "
            f"absent, {sum(1 for a in present if a.vet)} on VET. Per-person rates are on the "
            "Associate performance page (for deployment and coaching only).",
            st["base"],
        )
    )

    # --- 10. PM shift --------------------------------------------------------------------------
    pm = tw.pm.view()
    s.append(Paragraph("10. PM shift — yard, GTDR and close-down", st["h2"]))
    s.append(
        _table(
            [["Truck", "Type", "Trailer / trip", "Expected", "Arrived", "Left", "GTDR", "Note"]]
            + [
                [
                    t["id"],
                    t["type_label"].split(" (")[0],
                    t.get("trip_id") or t["trailer"],
                    t["eta_clock"],
                    t["arrived_clock"] or "—",
                    t["departed_clock"] or t["status"].replace("_", " "),
                    ", ".join(f"{g['gtdr_id']} {g['status']}" for g in t["gtdr_records"] if g),
                    t.get("why")
                    or (
                        f"{t.get('stacks_out', 0)} pallet stacks out"
                        if t["type"] == "pallet_truck"
                        else ""
                    ),
                ]
                for t in pm["trucks"]
            ],
            [W * x for x in (0.07, 0.15, 0.13, 0.09, 0.09, 0.1, 0.19, 0.18)],
            st=st,
        )
    )
    s.append(Spacer(1, 3))
    s.append(
        _table(
            [["PM associate chore", "Done", "Total", "When"]]
            + [[c["label"], c["done"], c["total"], c["when"]] for c in pm["chores"]],
            [W * 0.45, W * 0.12, W * 0.12, W * 0.31],
            st=st,
        )
    )
    s.append(
        Paragraph(
            "GTDR: arriving trucks do the outside phase, then the inside phase; leaving trucks "
            "the inside phase, then the outside phase. Handed over: "
            + ("; ".join(pm["handover"]) or "nothing")
            + ".",
            st["base"],
        )
    )

    # --- 11. tomorrow ----------------------------------------------------------------------------
    s.append(Paragraph("11. Tomorrow", st["h2"]))
    if co.plan:
        ofd = co.known_ofd()
        s.append(
            Paragraph(
                f"Final truckfile v{co.truckfile_version} · plan v{co.plan['version']} "
                f"({co.plan.get('status')}) · OFD {ofd['ofd_volume']:,} parcels, of which "
                f"{ofd['already_on_floor'] + ofd['arrived_on_trailer']:,} already arrived today; "
                f"{ofd['linehaul_at_risk']:,} at risk of arriving late. The full detail is in "
                "the next-shift pack (separate PDF).",
                st["base"],
            )
        )
    else:
        s.append(Paragraph("The final truckfile is not published yet.", st["base"]))

    # --- 12. glossary ---------------------------------------------------------------------------
    s.append(Paragraph("12. Glossary", st["h2"]))
    for term, text in (
        ("Stow buffered", "In the aisle hamper, waiting to be scanned into a bag."),
        ("FSAF", "A stower scanned the wrong bag; caught by the scan and corrected."),
        ("WIP band", "The range of minutes of stow work waiting that keeps the floor flowing."),
        ("Wave", "A group of routes with the same stage-by and departure window."),
        ("GTDR", "The dock-and-release check every truck gets on arrival and departure."),
        ("Carry-over", "Rollover, cluster transfer and re-attempts that go into tomorrow."),
        ("TPH / SPH", "Parcels per total paid hour / per direct associate hour."),
    ):
        s.append(Paragraph(f"<b>{term}</b> — {text}", st["base"]))
    s.append(Spacer(1, 6))
    s.append(
        Paragraph(
            "Simulated station — every name, trip and number is synthetic. Metric definitions "
            "follow the station's documented ones where available; others are proposed.",
            st["small"],
        )
    )

    def footer(canvas, d):
        canvas.saveState()
        canvas.setFont("Helvetica", 7)
        canvas.setFillColor(MUTED)
        canvas.drawString(
            15 * mm, 9 * mm, f"StationOS · shift report {sess.get('ofd_date')} · simulated station"
        )
        canvas.drawRightString(A4[0] - 15 * mm, 9 * mm, f"page {d.page}")
        canvas.restoreState()

    doc.build(s, onFirstPage=footer, onLaterPages=footer)
    return buf.getvalue()


def _clock(minute: float) -> str:
    m = int(round(minute))
    day, m = divmod(m, 1440)
    label = f"{m // 60:02d}:{m % 60:02d}"
    return label if day == 0 else (f"{label} (prev. day)" if day < 0 else f"{label}+{day}d")
