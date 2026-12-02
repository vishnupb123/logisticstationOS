"""The next-shift pack (v2.4): everything about tomorrow's shift in one place.

When the final truckfile is published the whole plan runs at once (the
close-out builds the plan straight away): headcount and the three staffing
options, the VET/VTO recommendation, the job rotation, and the three
calculators for tomorrow (TPH & headcount, pick & stage headcount, per-wave
pick & stage progress). The pack adds what the station already knows about
tomorrow: trucks still to come, trucks that already arrived today and how
many of their parcels are on the floor, carry-over, who leads each shift,
what the PM shift handed over, and the risks with what covers each one.

It is rebuilt from the current state every time it is read, so it always
matches the latest truckfile and plan; the PDF says which versions it used.
Everything is synthetic; formulas and thresholds are labelled observed or
proposed as in `calculators.py`.
"""

from __future__ import annotations

import io
from typing import TYPE_CHECKING

from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.platypus import KeepTogether, PageBreak, Paragraph, SimpleDocTemplate, Spacer

from app.simulation.station_ops import calculators as calc
from app.simulation.station_ops.plan_pdf import MUTED, _styles, _table, plan_story

if TYPE_CHECKING:  # pragma: no cover
    from app.simulation.station_ops.model import StationOpsTwin

#: proposed TPH targets (same defaults as the live calculator)
TPH_TARGETS = {"Last week": 60.0, "Goal": 72.0}
SEV_ORDER = {"high": 0, "medium": 1, "low": 2}
#: Sort paths whose associates move to pick & stage when sort ends (as in the twin).
_TO_PICK = (
    "auto_induct_loader",
    "labeler",
    "container_building",
    "induct",
    "non_con_handling",
    "stow",
    "pick",
)


def _clock(minute: float) -> str:
    m = int(round(minute))
    day, m = divmod(m, 1440)
    label = f"{m // 60:02d}:{m % 60:02d}"
    return label if day <= 0 else f"{label}+{day}d"


def _tclock(minute: float) -> str:
    """A time on tomorrow's clock; before midnight it is today's evening."""
    return f"{_clock(minute % 1440)} (today)" if minute < 0 else _clock(minute)


def _trucks(tw: StationOpsTwin) -> tuple[list[dict], list[dict]]:
    co = tw.closeout
    pick = tw.config.cycle.pick_start_minute
    to_come, here = [], []
    for t in co.trips:
        if t.get("arrived_early"):
            tr = next(
                (x for x in tw.pm.trucks if x.get("trip_id") == t["trip_id"]),
                {"unloaded": t.get("on_floor", 0), "units": t["known_volume"]},
            )
            here.append(
                {
                    "trip_id": t["trip_id"],
                    "origin": t["origin"],
                    "arrived": t["arrived_early"],
                    "units": t["known_volume"],
                    "on_floor": tr.get("unloaded", 0),
                    "on_trailer": max(0, t["known_volume"] - tr.get("unloaded", 0)),
                }
            )
            continue
        eta = t["planned_arrival"] + t["known_delay"]
        if t["known_cancelled"]:
            status = "cancelled"
        elif eta > pick - 60:
            status = "at risk (after pick start − 60 min)"
        elif t["known_delay"] > 0:
            status = f"delayed +{t['known_delay']:.0f} min (in time)"
        else:
            status = "on time"
        to_come.append(
            {
                "trip_id": t["trip_id"],
                "origin": t["origin"],
                "via_ferry": t["via_ferry"],
                "sailing": t.get("sailing"),
                "planned": _tclock(t["planned_arrival"]),
                "eta": _tclock(eta),
                "eta_minute": eta,
                "delay": round(t["known_delay"]),
                "units": t["known_volume"],
                "status": status,
                "added": t.get("added", False),
                "last_checked": t.get("last_checked"),
            }
        )
    to_come.sort(key=lambda x: x["eta_minute"])
    return to_come, here


def _calculators(tw: StationOpsTwin, plan: dict) -> dict:
    """The three calculators, run for tomorrow from the plan (inputs shown)."""
    c = tw.config
    opts = plan.get("options") or {}
    rec = next((o for o in opts.get("options", []) if o["key"] == opts.get("recommended")), None)
    volume = float(rec["planned_volume"] if rec else plan["ofd"]["ofd_volume"]) or 1.0
    filled = [a for a in plan["assignments"] if a["login"]]
    sort_staff = sum(1 for a in filled if a["path"] not in ("pick",))
    pick_staff = sum(1 for a in filled if a["path"] == "pick")
    sort_end = c.cycle.pick_start_minute - c.cycle.sequencing_minutes
    window = max(1.0, (sort_end - c.induct.start_minute) / 60)
    live = calc.defaults(tw)["tph"]
    night = next((sh for sh in c.pm_shift.leaders if sh.start_minute < 300), None)
    vet_vto_h = ((rec["vet"] - rec["vto"]) * window) if rec else 0.0
    tph_in = {
        **live,
        "volume": volume,
        "sort_window_hours": round(window, 2),
        "staff": [
            {"group": "Sort associates", "staff": sort_staff, "hours_each": 10, "direct": True},
            {
                "group": "Sort supervisors",
                "staff": night.supervisors if night else 2,
                "hours_each": 10,
                "direct": False,
            },
            {
                "group": "Pick & stage associates",
                "staff": pick_staff,
                "hours_each": 4,
                "direct": True,
            },
            {"group": "Pick & stage supervisors", "staff": 1, "hours_each": 6, "direct": False},
            {"group": "Support (quality, stores)", "staff": 1, "hours_each": 8, "direct": False},
        ],
        "vet_vto_hours": round(vet_vto_h, 1),
        "targets": TPH_TARGETS,
    }
    tph = calc.tph_calc(calc.TphIn(**tph_in))
    routes = int(plan["needs"]["routes"])
    rct = calc._observed_rct(tw) or 13.0
    waves = c.outbound.wave_stage_by_minutes or [c.cycle.pick_start_minute + 60]
    pick_window = max(30.0, max(waves) - c.cycle.pick_start_minute)
    # everyone in induct / stow / pick moves to pick & stage when sort is done
    pickers = sum(1 for a in filled if a["path"] in _TO_PICK)
    if rec:
        pickers += rec["vet"] - rec["vto"]
    pick_in = {
        "volume": volume,
        "routes": routes,
        "rct_minutes": rct,
        "pick_window_minutes": round(pick_window),
        "traffic_controllers": max(1, round(routes / 15)),
        "on_site": max(0, pickers),
    }
    pick = calc.pick_hc_calc(calc.PickHcIn(**pick_in))
    per_wave = [
        routes // len(waves) + (1 if i < routes % len(waves) else 0) for i in range(len(waves))
    ]
    progress, cum = [], 0
    for i, sb in enumerate(waves):
        cum += per_wave[i]
        res = calc.progress_calc(
            calc.ProgressIn(
                staging_hc=max(0, pickers),
                minutes_remaining=max(0.0, sb - c.cycle.pick_start_minute),
                pick_lists=cum,
                rct_minutes=rct,
            )
        )
        progress.append(
            {
                "wave": i + 1,
                "stage_by": _clock(sb),
                "routes": per_wave[i],
                "cumulative_routes": cum,
                **res,
            }
        )
    return {
        "tph": {"inputs": tph_in, "result": tph},
        "pick_hc": {"inputs": pick_in, "result": pick},
        "progress": progress,
        "rct_source": "today's observed route cycle time"
        if calc._observed_rct(tw)
        else "default 13 min (proposed)",
        "note": "Run for tomorrow from the plan's recommended option: planned volume, planned "
        "assignments, and the same wave times. Formulas observed (owner's calculators); "
        "defaults proposed.",
    }


def _risks(
    tw: StationOpsTwin, plan: dict | None, trucks: list[dict], here: list[dict], calcs: dict | None
) -> list[dict]:
    co = tw.closeout
    ofd = co.known_ofd()
    out: list[dict] = []

    def add(sev, risk, detail, mitigation, owner):
        out.append(
            {
                "severity": sev,
                "risk": risk,
                "detail": detail,
                "mitigation": mitigation,
                "owner": owner,
            }
        )

    at_risk = [t for t in trucks if t["status"].startswith("at risk")]
    if at_risk:
        vol = sum(t["units"] for t in at_risk)
        share = vol / max(1, ofd["ofd_volume"])
        add(
            "high" if share > 0.15 else "medium",
            "Late linehaul volume",
            f"{vol:,} parcels ({share:.0%} of OFD) on "
            + ", ".join(f"{t['trip_id']} (ETA {t['eta']})" for t in at_risk[:5])
            + " may arrive after pick start.",
            "Staff per the recommended option; Inbound agent watches the trips and "
            "recommends moving pick start or a cycle change if they slip further; "
            "unload them first (priority doors).",
            "Inbound agent · night manager",
        )
    ferries = [t for t in trucks if t["via_ferry"] and not t["status"].startswith("cancel")]
    if ferries:
        add(
            "medium",
            "Ferry revisions after the final truckfile",
            f"{len(ferries)} ferry trip(s); sailings can still change overnight "
            f"(last checked {ferries[0].get('last_checked') or 'not yet'}).",
            "Hourly truckfile refresh (automatic) and a ferry check before the night "
            "shift; the plan is re-run if anything changes.",
            "Shift Planning agent · PM supervisor",
        )
    cancelled = [t for t in trucks if t["status"] == "cancelled"]
    if cancelled:
        vol = sum(t["units"] for t in cancelled)
        add(
            "medium",
            "Cancelled trips",
            f"{vol:,} parcels won't come ({', '.join(t['trip_id'] for t in cancelled)}).",
            "Volume removed from the plan; VTO offered if the roster is now above need.",
            "Shift Planning agent",
        )
    if plan:
        gap = plan.get("gap", 0)
        if gap > 0.5:
            add(
                "high" if gap > 3 else "medium",
                "Staffing shortfall",
                f"{gap:.1f} heads short of the plan's need (expected show "
                f"{plan['show']['expected']}).",
                "Post the recommended VET early (later offers get fewer takers); "
                "cross-train flex associates to pick & stage.",
                "Night manager (approval)",
            )
        elif gap < -0.5:
            add(
                "low",
                "Surplus staff",
                f"{-gap:.1f} heads above need — TPH falls if everyone works.",
                "Offer VTO per the recommended option (needs approval).",
                "Night manager (approval)",
            )
        if plan.get("status") != "approved":
            add(
                "medium",
                "Plan not approved yet",
                f"Plan v{plan['version']} is a draft.",
                "Approve it (or choose another option) before the night shift starts — "
                "offers and the rotation wait on it.",
                "PM manager",
            )
        if plan.get("rotation_violations"):
            add(
                "low",
                "Job-rotation exceptions",
                f"{plan['rotation_violations']} assignment(s) break the rotation rule.",
                "Re-run the rotation after VET/VTO answers come in, or accept the exception.",
                "Shift Planning agent",
            )
        unfilled = sum(1 for a in plan["assignments"] if not a["login"])
        if unfilled:
            add(
                "medium",
                "Unfilled positions",
                f"{unfilled} planned position(s) have no associate.",
                "VET for the unfilled tasks; else move a stower at the start of shift.",
                "Night manager",
            )
    if co.callouts:
        add(
            "low",
            "Call-outs",
            f"{len(co.callouts)} associate(s) called out for tomorrow.",
            "Already removed from the expected show; covered by the VET recommendation.",
            "Night manager",
        )
    if calcs:
        tph = calcs["tph"]["result"]
        goal = TPH_TARGETS["Goal"]
        if tph["tph"] and tph["tph"] < goal:
            add(
                "low",
                "TPH below goal",
                f"Calculator TPH {tph['tph']} vs goal {goal:g} (sort + pick & stage staff "
                "hours in the calculator; the plan's hourly-labour TPH is shown with the "
                "staffing options).",
                f"{next((t['meaning'] for t in tph['targets'] if t['name'] == 'Goal'), '')} — "
                "VTO, or fewer support hours, if volume allows.",
                "Night manager",
            )
        late_waves = [w for w in calcs["progress"] if w["at_risk"]]
        if late_waves:
            add(
                "high",
                "Pick & stage waves at risk",
                "; ".join(
                    f"wave {w['wave']} short by {w['routes_at_risk']} route(s)" for w in late_waves
                )
                + " at planned pickers.",
                "Move routes to a later wave, add VET pickers, or start pick & stage "
                "with dedicated pickers before sort ends.",
                "Outbound agent · night supervisors",
            )
        ph = calcs["pick_hc"]["result"]
        if ph.get("gap") is not None and ph["gap"] < 0:
            add(
                "medium",
                "Pick & stage headcount",
                f"{ph['total_heads_required']} heads needed for pick & stage, "
                f"{ph['on_site']} planned.",
                ph["advice"] or "",
                "Night manager",
            )
    on_trailer = [h for h in here if h["on_trailer"] > 0]
    if on_trailer:
        add(
            "medium",
            "Parcels still on early trailers",
            ", ".join(f"{h['trip_id']}: {h['on_trailer']:,}" for h in on_trailer) + ".",
            "Unload these first at shift start (they are already at a door).",
            "Night supervisors",
        )
    items = tw.pm.handover if tw.pm.ended else []
    if items:
        bags = any("bag" in i for i in items)
        add(
            "medium" if bags else "low",
            "PM handover",
            "; ".join(items) + ".",
            (
                "Open / refill bags before induct starts — stow can't use a location "
                "without an open bag. "
                if bags
                else ""
            )
            + "The rest is picked up at the start of the night shift.",
            "Night supervisors",
        )
    missing = tw.dwell.open_items()
    wrong = [r for r in tw.dwell.items if r["status"] == "left_with_wrong_route"]
    if missing or wrong:
        add(
            "low",
            "Missing parcels",
            f"{len(missing)} still missing, {len(wrong)} went out in another route's bag.",
            "Drivers return the wrong-route parcels; they are re-attempted tomorrow "
            "(already in the carry-over).",
            "Quality agent",
        )
    out.sort(key=lambda r: SEV_ORDER[r["severity"]])
    return out


def pack(tw: StationOpsTwin) -> dict:
    co = tw.closeout
    plan = co.plan
    trucks, here = _trucks(tw)
    ofd = co.known_ofd()
    calcs = _calculators(tw, plan) if plan else None
    leaders = [
        {k: v for k, v in s.items() if k not in ("start_minute", "end_minute")}
        for s in tw.pm.leaders
    ]
    return {
        "ready": co.final_published_at is not None and plan is not None,
        "date": co.tomorrow.isoformat(),
        "generated_clock": _clock(tw.now_minute),
        "truckfile_version": co.truckfile_version,
        "final_published_clock": _clock(co.final_published_at)
        if co.final_published_at is not None
        else None,
        "plan_version": plan["version"] if plan else None,
        "plan_status": plan.get("status") if plan else None,
        "volume": {
            **ofd,
            # in-time linehauls not yet here (the rest of linehaul_in_time already arrived)
            "still_to_come": ofd["linehaul_in_time"]
            - ofd["already_on_floor"]
            - ofd["arrived_on_trailer"],
        },
        "trucks_to_come": trucks,
        "trucks_already_here": here,
        "plan": None
        if plan is None
        else {
            "needs": plan["needs"],
            "show": plan["show"],
            "gap": plan["gap"],
            "options": plan.get("options"),
            "totals": plan["labor_plan"]["totals"],
            "offers_recommended": plan.get("offers_recommended") or [],
            "rotation_compliance": plan["rotation_compliance"],
            "rotation_violations": plan["rotation_violations"],
            "assignments": plan["assignments"],
            "zones": plan.get("zones", []),
        },
        "opportunities": [
            {
                "id": o["id"],
                "type": o["type"],
                "frame": o.get("frame"),
                "headcount": o.get("headcount"),
                "status": o["status"],
                "accepted": len(o.get("accepted", [])),
                "submitted": len(o.get("submitted", [])),
            }
            for o in co.opportunities.items
        ],
        "calculators": calcs,
        "leaders": leaders,
        "pm_handover": tw.pm.handover if tw.pm.ended else [],
        "risks": _risks(tw, plan, trucks, here, calcs),
        "simulated": True,
    }


# --- PDF --------------------------------------------------------------------------------------


def next_shift_pdf(tw: StationOpsTwin) -> bytes:
    p = pack(tw)
    co = tw.closeout
    plan = co.plan
    if plan is None:
        raise ValueError(
            "no plan yet — the next-shift pack is built when the final truckfile is published"
        )
    st = _styles()
    buf = io.BytesIO()
    W = A4[0] - 30 * mm
    doc = SimpleDocTemplate(
        buf,
        pagesize=A4,
        leftMargin=15 * mm,
        rightMargin=15 * mm,
        topMargin=14 * mm,
        bottomMargin=16 * mm,
        title=f"Next-shift pack {p['date']}",
        author="StationOS (simulated station)",
    )
    s: list = []
    approved = plan.get("status") == "approved"
    s.append(
        Paragraph("STATIONOS · NEXT-SHIFT PACK · SIMULATED STATION, SYNTHETIC DATA", st["kicker"])
    )
    s.append(Paragraph(f"Next shift — {co.tomorrow.strftime('%A %d %B %Y')}", st["h1"]))
    badge = (
        f"<font color='#22702f'><b>PLAN APPROVED</b></font> by {plan.get('approved_by')} at "
        f"{plan.get('approved_clock')}"
        if approved
        else "<font color='#a8261b'><b>PLAN DRAFT — waiting for approval</b></font>"
    )
    s.append(
        Paragraph(
            f"{badge} · truckfile v{p['truckfile_version']} (final published "
            f"{p['final_published_clock'] or '—'}) · plan v{p['plan_version']} · generated "
            f"{p['generated_clock']}",
            st["base"],
        )
    )
    s.append(Spacer(1, 6))

    v = p["volume"]
    pl = p["plan"]
    calcs = p["calculators"]
    tph = calcs["tph"]["result"] if calcs else {}
    opts = pl["options"] or {}
    rec = next((o for o in opts.get("options", []) if o["key"] == opts.get("recommended")), None)
    still = sum(t["units"] for t in p["trucks_to_come"] if t["status"] != "cancelled")
    # --- 1. at a glance ----------------------------------------------------------------------
    s.append(Paragraph("1. At a glance", st["h2"]))
    s.append(
        _table(
            [
                [
                    "OFD volume",
                    "Already here",
                    "Still to come",
                    "At risk",
                    "Routes · SPR",
                    "Planned TPH",
                ],
                [
                    f"{v['ofd_volume']:,}",
                    f"{v['already_on_floor'] + v['arrived_on_trailer']:,}",
                    f"{still:,} ({len(p['trucks_to_come'])} trucks)",
                    f"{v['linehaul_at_risk']:,}",
                    f"{pl['needs']['routes']} · {pl['needs']['spr']}",
                    f"{tph.get('tph') or '—'}",
                ],
                [
                    "Headcount needed",
                    "Expected show",
                    "Gap",
                    "VET / VTO",
                    "Rotation",
                    "Risks (high)",
                ],
                [
                    pl["needs"]["headcount"],
                    pl["show"]["expected"],
                    f"{pl['gap']:+.1f}",
                    rec["offer"] if rec else "—",
                    f"{pl['rotation_compliance']:.0%}",
                    f"{len(p['risks'])} ({sum(1 for r in p['risks'] if r['severity'] == 'high')})",
                ],
            ],
            [W / 6] * 6,
            st=st,
        )
    )
    s.append(
        Paragraph(
            "<b>How to read this:</b> OFD (out for delivery) volume is what tomorrow's routes "
            "will carry: linehauls expected before pick start plus today's carry-over. "
            "“Already here” is tomorrow's volume that arrived today. TPH (throughput per "
            "hour) = volume ÷ all paid hours. The gap is needed heads minus expected show "
            "(+ short, − surplus).",
            st["small"],
        )
    )

    # --- 2. volume ---
    s.append(Paragraph("2. Where tomorrow's volume comes from", st["h2"]))
    s.append(
        _table(
            [
                ["Source", "Parcels", "Meaning"],
                [
                    "Unloaded today (on the floor)",
                    f"{v['already_on_floor']:,}",
                    "Tomorrow's linehauls that arrived during the PM shift and were unloaded",
                ],
                [
                    "On an early trailer",
                    f"{v['arrived_on_trailer']:,}",
                    "Arrived today, not yet unloaded — at a door",
                ],
                [
                    "Linehauls in time",
                    f"{v['linehaul_in_time'] - v['already_on_floor'] - v['arrived_on_trailer']:,}",
                    "Expected ≥ 60 min before pick start",
                ],
                [
                    "Linehauls at risk",
                    f"{v['linehaul_at_risk']:,}",
                    "Expected later — not in OFD unless they make it; covered by the option",
                ],
                ["Cancelled", f"{v['cancelled']:,}", "Won't arrive"],
                ["Rollover", f"{v['rollover']:,}", "Missed today's cycle"],
                ["Cluster transfer", f"{v['cluster_transfer']:,}", "Found by sweeps / scrubs"],
                ["Re-attempts", f"{v['reattempt']:,}", "Undelivered today, back to the station"],
                ["Late trailer", f"{v['late_trailer']:,}", "Unplanned trailer after the cut"],
                [
                    "<b>OFD volume</b>",
                    f"<b>{v['ofd_volume']:,}</b>",
                    "In-time linehauls + carry-over",
                ],
            ],
            [W * 0.3, W * 0.15, W * 0.55],
            st=st,
        )
    )

    # --- 3. trucks ---
    s.append(Paragraph("3. Trucks", st["h2"]))
    if p["trucks_already_here"]:
        s.append(Paragraph("<b>Already arrived today</b>", st["base"]))
        s.append(
            _table(
                [["Trip", "Origin", "Arrived", "Parcels", "On the floor", "On the trailer"]]
                + [
                    [
                        h["trip_id"],
                        h["origin"],
                        h["arrived"],
                        f"{h['units']:,}",
                        f"{h['on_floor']:,}",
                        f"{h['on_trailer']:,}",
                    ]
                    for h in p["trucks_already_here"]
                ],
                [W * x for x in (0.18, 0.2, 0.14, 0.16, 0.16, 0.16)],
                st=st,
            )
        )
        s.append(Spacer(1, 4))
    s.append(Paragraph("<b>Still to come</b>", st["base"]))
    s.append(
        _table(
            [["Trip", "Origin", "Mode", "Planned", "ETA", "Parcels", "Status"]]
            + [
                [
                    t["trip_id"] + (" (added)" if t["added"] else ""),
                    t["origin"],
                    f"ferry {t['sailing'] or ''}".strip() if t["via_ferry"] else "road",
                    t["planned"],
                    t["eta"],
                    f"{t['units']:,}",
                    t["status"],
                ]
                for t in p["trucks_to_come"]
            ],
            [W * x for x in (0.14, 0.15, 0.13, 0.1, 0.1, 0.1, 0.28)],
            st=st,
        )
    )

    # --- 4. risks ---
    s.append(Paragraph("4. Risks and what covers them", st["h2"]))
    sev_col = {"high": "#a8261b", "medium": "#9a6200", "low": "#6e6e73"}
    s.append(
        _table(
            [["", "Risk", "Detail", "Mitigation", "Owner"]]
            + [
                [
                    f"<font color='{sev_col[r['severity']]}'><b>{r['severity'].upper()}</b></font>",
                    r["risk"],
                    r["detail"],
                    r["mitigation"],
                    r["owner"],
                ]
                for r in p["risks"]
            ]
            or [["—", "No open risks", "", "", ""]],
            [W * x for x in (0.1, 0.16, 0.29, 0.31, 0.14)],
            st=st,
        )
    )

    # --- 5. calculators ---
    if calcs:
        s.append(PageBreak())
        s.append(Paragraph("5. Calculators, run for tomorrow", st["h2"]))
        s.append(Paragraph(calcs["note"], st["small"]))
        ti = calcs["tph"]["inputs"]
        s.append(Paragraph("<b>TPH &amp; sortation headcount</b>", st["base"]))
        s.append(
            _table(
                [["Task", "Rate / h", "Volume", "HC (exact)", "HC needed"]]
                + [
                    [t["task"], t["rate"], f"{t['volume']:,}", t["hc"], t["hc_required"]]
                    for t in tph["tasks"]
                ],
                [W * x for x in (0.34, 0.16, 0.18, 0.16, 0.16)],
                st=st,
            )
        )
        s.append(Spacer(1, 3))
        s.append(
            _table(
                [["Staff group", "Staff", "Hours each", "Hours", "Direct"]]
                + [
                    [
                        r["group"],
                        r["staff"],
                        r["hours_each"],
                        r["hours"],
                        "yes" if r["direct"] else "no",
                    ]
                    for r in tph["staff"]
                ]
                + [
                    ["VET (+) / VTO (−) hours", "", "", ti["vet_vto_hours"], ""],
                    ["<b>Total</b>", "", "", f"<b>{tph['total_hours']}</b>", ""],
                ],
                [W * x for x in (0.4, 0.15, 0.15, 0.15, 0.15)],
                st=st,
            )
        )
        s.append(
            Paragraph(
                f"Volume {ti['volume']:,.0f} · sort window {ti['sort_window_hours']} h → "
                f"<b>TPH {tph['tph']}</b> (volume ÷ total hours) · <b>SPH {tph['sph']}</b> "
                "(volume ÷ direct hours) · "
                + " · ".join(f"{t['name']} {t['tph']:g}: {t['meaning']}" for t in tph["targets"]),
                st["base"],
            )
        )
        ph = calcs["pick_hc"]["result"]
        pi = calcs["pick_hc"]["inputs"]
        s.append(Spacer(1, 5))
        s.append(Paragraph("<b>Pick &amp; stage headcount</b>", st["base"]))
        s.append(
            _table(
                [
                    [
                        "Routes",
                        "SPR",
                        "Route cycle time",
                        "Pick window",
                        "Pick heads",
                        "Traffic controllers",
                        "Total needed",
                        "Planned",
                        "Result",
                    ],
                    [
                        pi["routes"],
                        ph["spr"],
                        f"{pi['rct_minutes']} min",
                        f"{pi['pick_window_minutes']} min",
                        ph["pick_heads"],
                        ph["traffic_controllers"],
                        ph["total_heads_required"],
                        ph["on_site"],
                        ph["advice"] or "—",
                    ],
                ],
                [W / 9] * 9,
                st=st,
            )
        )
        s.append(Paragraph(f"Route cycle time: {calcs['rct_source']}.", st["small"]))
        s.append(Spacer(1, 5))
        s.append(Paragraph("<b>Pick &amp; stage progress by wave (at pick start)</b>", st["base"]))
        s.append(
            _table(
                [
                    [
                        "Wave",
                        "Stage by",
                        "Routes (cum.)",
                        "Capacity min",
                        "Work min",
                        "Difference",
                        "Verdict",
                    ]
                ]
                + [
                    [
                        w["wave"],
                        w["stage_by"],
                        f"{w['routes']} ({w['cumulative_routes']})",
                        w["capacity_minutes"],
                        w["required_minutes"],
                        w["difference_minutes"],
                        f"<font color='#a8261b'>at risk: {w['routes_at_risk']} route(s)</font>"
                        if w["at_risk"]
                        else f"ok (+{w['routes_ahead']} routes)",
                    ]
                    for w in calcs["progress"]
                ],
                [W * x for x in (0.08, 0.12, 0.15, 0.14, 0.14, 0.14, 0.23)],
                st=st,
            )
        )

    # --- 6. plan (options, VET/VTO, headcount, rotation, zones) ------------------------------
    s.append(Paragraph("6. Shift plan, VET/VTO and rotation", st["h2"]))
    s.extend(plan_story(co, plan, st, W))
    if p["opportunities"]:
        s.append(Paragraph("VET / VTO posted so far", st["h2"]))
        s.append(
            _table(
                [["Id", "Type", "Frame", "Headcount", "Submitted", "Accepted", "Status"]]
                + [
                    [
                        o["id"],
                        o["type"],
                        o["frame"] or "—",
                        o["headcount"],
                        o["submitted"],
                        o["accepted"],
                        o["status"],
                    ]
                    for o in p["opportunities"]
                ],
                [W * x for x in (0.12, 0.08, 0.26, 0.12, 0.12, 0.12, 0.18)],
                st=st,
            )
        )

    # --- 7. leaders & handover ----------------------------------------------------------------
    s.append(
        KeepTogether(
            [
                Paragraph("7. Who leads each shift", st["h2"]),
                _table(
                    [["Shift", "Time", "Sup.", "Mgr.", "Assoc.", "Duties", "People"]]
                    + [
                        [
                            ld["shift"],
                            f"{ld['start']}–{ld['end']}",
                            ld["supervisors"],
                            ld["managers"],
                            ld["associates"],
                            ld["duties"],
                            ", ".join(ld["people"]),
                        ]
                        for ld in p["leaders"]
                    ],
                    [W * x for x in (0.14, 0.12, 0.1, 0.09, 0.09, 0.22, 0.24)],
                    st=st,
                ),
            ]
        )
    )
    s.append(Paragraph("8. Handed over by the PM shift", st["h2"]))
    if p["pm_handover"]:
        for h in p["pm_handover"]:
            s.append(Paragraph(f"• {h}", st["base"]))
    else:
        s.append(Paragraph("Nothing left over — the PM shift finished its work.", st["base"]))
    s.append(Spacer(1, 8))
    s.append(
        Paragraph(
            "Rates, windows, thresholds, the option rule, the risk rules and every default are "
            "<b>proposed</b>; calculator formulas are observed from the owner's sheets. VET/VTO, "
            "the plan and the rotation need a person's approval; moves on the floor are done by "
            "people. Simulated station — every name, trip and number is synthetic.",
            st["small"],
        )
    )
    s.append(Spacer(1, 10))
    s.append(
        Paragraph(
            "Reviewed by (PM manager): ______________________   Received by (night manager): "
            "______________________",
            st["base"],
        )
    )

    def footer(canvas, d):
        canvas.saveState()
        canvas.setFont("Helvetica", 7)
        canvas.setFillColor(MUTED)
        canvas.drawString(
            15 * mm,
            9 * mm,
            f"StationOS · next-shift pack {p['date']} · truckfile v{p['truckfile_version']} · "
            f"plan v{p['plan_version']} {'approved' if approved else 'DRAFT'} · simulated station",
        )
        canvas.drawRightString(A4[0] - 15 * mm, 9 * mm, f"page {d.page}")
        canvas.restoreState()

    doc.build(s, onFirstPage=footer, onLaterPages=footer)
    return buf.getvalue()
