"""Station Assistant v2 analyses (HANDOFF_V2 §10.1).

Each topic follows the answer contract: headline → what happened (numbers)
→ why (causes, ranked) → what was done (decisions with who/when) → what to
do now → sources. Deterministic and authoritative; the LLM may only
summarise these facts (ADR-0013 grounding check unchanged).
"""

from __future__ import annotations

import re
from collections import Counter

from app.runtime.explain import Analysis, Section, Source, decisions
from app.simulation.station_ops import labor_plan as lp
from app.simulation.station_ops import metrics as engine
from app.simulation.station_ops import status as st
from app.simulation.station_ops.model import StationOpsTwin, clock
from app.simulation.station_ops.views_v2 import plan_vs_actual, stow_v2


def _todo(tw: StationOpsTwin, kinds: set[str]) -> list[str]:
    return [
        f"{w['id']} {w['title']} (owner {w['owner']}, expires {w['expires_clock']})"
        for w in tw.work_items.open_items()
        if w["kind"] in kinds or not kinds
    ][:6]


def cycles(tw: StationOpsTwin) -> Analysis:
    c = tw.config
    on_floor = sum(1 for p in tw.pkgs if p.status == "rolled_over" and p.arrived_at is not None)
    not_arrived = sum(1 for p in tw.pkgs if p.status == "rolled_over" and p.arrived_at is None)
    by_reason = Counter(
        "inducted after the cut"
        if p.inducted_at is not None
        else "still at problem solve"
        if p.problem
        else "waiting for induct"
        for p in tw.pkgs
        if p.status == "rolled_over" and p.arrived_at is not None
    )
    k = tw.counters
    if not tw.pick_started:
        head = (
            f"Pick for {c.cycle.name} starts at {clock(tw.cutoff / 60)}; induct is open "
            f"(belt run time left {tw.belt_run_minutes(tw.now_minute, tw.cutoff / 60) / 60:.1f} h)."
        )
    else:
        head = (
            f"Pick started for {c.cycle.name} at {clock(tw.cutoff / 60)} and blocked induct: "
            f"{on_floor + k['next_cycle']} package(s) on the floor missed the cycle, "
            f"{k['next_cycle']} moved to tomorrow's cycle cleanly, {k['held_wrong_cycle']} held as wrong-cycle."
        )
    sections = [
        Section(
            title="What happened",
            lines=[
                f"still on the floor (rolled over): {on_floor} — "
                + (", ".join(f"{v} {r}" for r, v in by_reason.items()) or "none"),
                f"arriving after the cut (not yet on site): {not_arrived}",
                f"force-induct sent {k['force_staged']} late package(s) straight to their route's cart",
                f"next cycle (changed): {k['next_cycle']}; wrong-cycle holds: {k['held_wrong_cycle']}",
            ],
        ),
        Section(
            title="Cycle actions",
            lines=[
                f"{x['clock']} {x['action'].replace('_', ' ')}"
                + (f" — {x.get('packages', '')} pkgs" if "packages" in x else "")
                + (f" ({x['minutes']:.0f} min)" if "minutes" in x else "")
                + (f" ({x['hours']:.0f} h)" if "hours" in x else "")
                for x in tw.cycle_changes
            ]
            or ["none"],
        ),
    ]
    dec = decisions(tw, {"force_induct", "change_cycle", "enable_cycle", "extend_cutoff"})
    if dec:
        sections.append(Section(title="Decisions (who / when / effect)", lines=dec))
    todo = _todo(tw, {"cycle_pick_started"})
    if todo:
        sections.append(Section(title="What to do now", lines=todo))
    return Analysis(
        topic="cycles",
        title="Cycle & pick start",
        headline=head,
        sections=sections,
        sources=[Source(kind="cycle", title=f"{len(tw.cycle_changes)} cycle action(s)")],
    )


def quality(tw: StationOpsTwin) -> Analysis:
    m = engine.compute(tw)
    q = m["quality"]["inputs"]
    top = q["top_impact"]
    lost = m["lost_hours"]
    dpmo = m["induct_downtime_dpmo"]
    rows = []
    for r in q["by_line"]:
        if not r["attempts"]:
            continue
        rows.append(
            f"{r['line']} ({'automated' if r['automated'] else 'manual'}): {r['attempts']} attempts, no-read "
            f"{(r['no_read'] or 0):.2%}, multi-read {(r['multi_read'] or 0):.2%}, misapplied label "
            f"{(r['misapplied_label'] or 0):.2%}, lost {lost['inputs']['by_line'].get(r['line'], 0)} h, "
            f"downtime DPMO {dpmo['inputs']['by_line'].get(r['line']) or '—'}"
        )
    worst_lost = lost["inputs"]["top_3"][0] if lost["inputs"]["top_3"] else None
    head = (
        f"Top quality issue: {top['issue'].replace('_', ' ')} on {top['line']} ({top['rate']:.2%})."
        if top
        else "No induct quality issues recorded yet."
    )
    if worst_lost and worst_lost[1] > 0:
        head += f" Most lost hours: {worst_lost[0]} ({worst_lost[1]} h of belt gaps)."
    sections = [
        Section(title="By line", lines=rows or ["no induct activity yet"]),
        Section(
            title="Station totals (documented definitions)",
            lines=[
                f"lost hours {lost['value']} h from {lost['inputs']['stops']} belt gaps of 20–120 s",
                f"induct downtime DPMO {dpmo['value']} (stops ÷ inducted × 1,000,000)",
                f"missed induct {m['missed_induct']['value']}; misdivert DPMO {m['misdivert_dpmo']['value']} "
                f"({m['misdivert_dpmo']['inputs']['by_kind']})",
                f"network missorts {m['network_missorts']['value']} ({m['network_missorts']['inputs']['by_reason']})",
            ],
        ),
    ]
    dec = decisions(
        tw, {"open_induct_line", "move_associates", "rebalance_finger", "approve_damaged"}
    )
    if dec:
        sections.append(Section(title="What was done", lines=dec))
    return Analysis(
        topic="quality",
        title="Induct quality & downtime by line",
        headline=head,
        sections=sections,
        sources=[Source(kind="metric", title="Quality metrics, lost hours, DPMO")],
    )


def stow_wip(tw: StationOpsTwin, text: str = "") -> Analysis:
    m = engine.compute(tw)
    w, comp = m["stow_wip_minutes"], m["stow_wip_compliance"]
    s = tw.config.settings
    ints = comp["inputs"]["timeline"]
    at = re.search(r"\b(\d{1,2}):?(\d{2})\b", text)
    focus = None
    if at:
        target = int(at.group(1)) * 60 + int(at.group(2))
        focus = min(ints, key=lambda x: abs(x["end"] - target), default=None) if ints else None
    out_band = [x for x in ints if not x["ok"]]
    head = (
        f"Stow WIP is {w['value']} min (INC {w['inputs']['inc_pending_stow']} ÷ Stow FPH {w['inputs']['stow_fph']} × 60) "
        f"against the {s.stow_wip_lower_min:g}–{s.stow_wip_upper_min:g} min band; compliance "
        f"{(comp['value'] or 0):.0%} over {comp['inputs']['intervals']} 15-minute intervals "
        f"(target {s.stow_wip_compliance_target:.0%})."
    )
    lines = []
    if focus:
        lines.append(
            f"interval ending {focus['clock']}: average WIP {focus['wip']} min — "
            + ("within band" if focus["ok"] else "out of band")
        )
    lines += [
        f"{x['clock']}: {x['wip']} min {'(above)' if x['wip'] > s.stow_wip_upper_min else '(below)'}"
        for x in out_band[:10]
    ]
    why = []
    hi = [x for x in out_band if x["wip"] > s.stow_wip_upper_min]
    lo = [x for x in out_band if x["wip"] < s.stow_wip_lower_min]
    if hi:
        why.append(
            f"{len(hi)} interval(s) above band: stow capacity below induct (or no stow flow right after "
            "sort start / a break) — buffered work piles up"
        )
    if lo:
        why.append(
            f"{len(lo)} interval(s) below band: inbound running dry or more stowers than the flow needs"
        )
    sections = [
        Section(title="Out-of-band intervals", lines=lines or ["none"]),
        Section(title="Why", lines=why or ["WIP stayed inside the band"]),
    ]
    dec = decisions(tw, {"add_stowers", "move_associates", "rebalance_finger"})
    if dec:
        sections.append(Section(title="What was done", lines=dec))
    return Analysis(
        topic="stow_wip",
        title="Stow WIP & compliance",
        headline=head,
        sections=sections,
        sources=[Source(kind="metric", title="Stow WIP (documented formula)")],
    )


def receive(tw: StationOpsTwin) -> Analysis:
    arrived = [p for p in tw.pkgs if p.arrived_at is not None]
    unplanned = [p for p in arrived if not p.planned]
    expected = sum(
        t.volume * t.unplanned_share
        for i, t in enumerate(tw.config.linehauls)
        if tw.trips[i].yard_at is not None
    )
    by_trip = Counter(tw.config.linehauls[p.trip].trip_id for p in unplanned if p.trip >= 0)
    surge = sum(1 for p in unplanned if p.trip < 0)
    head = (
        f"{len(unplanned):,} unplanned package(s) have arrived ({len(unplanned) / max(1, len(arrived)):.0%} of "
        f"{len(arrived):,} arrived) vs ~{expected:,.0f} expected from the manifests"
        + (f"; {surge} came in an unplanned surge." if surge else ".")
    )
    planned = [p for p in arrived if p.planned]
    sections = [
        Section(
            title="Planned vs. unplanned",
            lines=[
                f"planned arrived {len(planned):,}, inducted {sum(1 for p in planned if p.inducted_at):,}, stowed {sum(1 for p in planned if p.stowed_at):,}",
                f"unplanned arrived {len(unplanned):,}, inducted {sum(1 for p in unplanned if p.inducted_at):,}, stowed {sum(1 for p in unplanned if p.stowed_at):,}",
            ],
        ),
        Section(
            title="Top trips by unplanned volume",
            lines=[f"{t}: {n}" for t, n in by_trip.most_common(5)] or ["none"],
        ),
    ]
    return Analysis(
        topic="receive",
        title="Receive: planned vs. unplanned",
        headline=head,
        sections=sections,
        sources=[Source(kind="linehaul", title=f"{len(tw.config.linehauls)} trips")],
    )


def containers(tw: StationOpsTwin) -> Analysis:
    rows = []
    for c in tw.containers:
        pend = sum(
            1
            for i in c["pkgs"]
            if tw.pkgs[i].status in ("pending_receive", "pending_induct", "inducting")
        )
        if pend:
            rows.append((tw.config.linehauls[c["trip"]].trip_id, c, pend))
    unloaded = [r for r in rows if r[1]["unloaded_at"] is not None]
    head = (
        f"{len(rows)} container(s) still pending induct ({sum(r[2] for r in rows):,} packages); "
        f"{len(unloaded)} of them are already unloaded on the dock."
    )
    lines = [
        f"{t} {c['type'].lower()} {c['id']}: {p}/{len(c['pkgs'])} pending"
        + (
            f", unloaded {clock(c['unloaded_at'] / 60)}"
            if c["unloaded_at"] is not None
            else ", still on the trailer"
        )
        for t, c, p in sorted(rows, key=lambda r: (r[1]["unloaded_at"] is None, -r[2]))[:12]
    ]
    return Analysis(
        topic="containers",
        title="Containers pending induct",
        headline=head,
        sections=[Section(title="Containers", lines=lines or ["none pending"])],
        sources=[Source(kind="container", title=f"{len(tw.containers)} containers")],
    )


def ageing(tw: StationOpsTwin) -> Analysis:
    from app.simulation.station_ops.views_v2 import ageing_v2

    a = ageing_v2(tw)
    old = [
        (g["group"], r["status"], r["2 days"] + r["3 days"] + r["4+ days"])
        for g in a["forward"]
        for r in g["rows"]
    ]
    old = [x for x in old if x[2]]
    head = (
        f"{sum(x[2] for x in old)} package(s) have been in a status for 2+ days; "
        f"{len(a['missing_packages'])} marked missing, {len(a['lost_packages'])} marked lost."
    )
    sc = [
        f"{s['kind'].replace('_', '-')} scrub at {clock(s['minute'])}: {s['resolved']} resolved"
        for s in a["scrubs"]
    ]
    return Analysis(
        topic="ageing",
        title="Ageing",
        headline=head,
        sections=[
            Section(
                title="2+ days by status",
                lines=[f"{g} / {s}: {n}" for g, s, n in sorted(old, key=lambda x: -x[2])]
                or ["none"],
            ),
            Section(title="Scrubs", lines=sc or ["no scrub run yet today"]),
            Section(
                title="What to do now",
                lines=_todo(
                    tw, {"review_missing", "review_lost", "in_station_scrub", "on_road_scrub"}
                )
                or ["nothing open"],
            ),
        ],
        sources=[Source(kind="ageing", title="Ageing (forward + reverse)")],
    )


def labor_plan(tw: StationOpsTwin, text: str = "") -> Analysis:
    co = tw.closeout
    tomorrow = co.started_at is not None
    plan = (
        co.labor_plan()
        if tomorrow
        else lp.build_plan(tw.config, tw.config.planned_volume, pick_start=tw.cutoff / 60)
    )
    hrs = re.findall(r"\b(\d{1,2}):?(\d{2})\b", text)
    sel = list(range(len(plan["hour_minutes"])))
    if len(hrs) >= 2:
        a = int(hrs[0][0]) * 60 + int(hrs[0][1])
        b = int(hrs[1][0]) * 60 + int(hrs[1][1])
        sel = [i for i, h in enumerate(plan["hour_minutes"]) if a <= h < b] or sel
    lines = [
        f"{plan['hours'][i]}: need {plan['needed_by_hour'][i]} HC, expected {plan['available_by_hour'][i]} "
        f"({'short ' + str(plan['gap_by_hour'][i]) if plan['gap_by_hour'][i] > 0 else 'covered'})"
        for i in sel
    ]
    short = [i for i in sel if plan["gap_by_hour"][i] > 0.5]
    t = plan["totals"]
    head = (
        f"{'Tomorrow' if tomorrow else 'Today'}: show {t['show_hours']} h vs needed {t['needed_hours']} h; "
        + (
            f"short in {len(short)} of {len(sel)} hour(s) asked about."
            if short
            else f"covered in all {len(sel)} hour(s) asked about."
        )
    )
    sections = [Section(title="By hour", lines=lines)]
    if tomorrow:
        sections.append(
            Section(
                title="Opportunities",
                lines=[
                    f"{o['id']} {o['type']} {o['frame']}: {len(o['submitted'])} submitted / {len(o['accepted'])} accepted of {o['headcount']} ({o['status']})"
                    for o in co.opportunities.items
                ]
                or ["none posted"],
            )
        )
        recs = co.opportunities.recommendations()
        sections.append(
            Section(
                title="Still to post",
                lines=[f"{r['type']} {r['headcount']} HC {r['frame']}" for r in recs]
                or ["nothing"],
            )
        )
    return Analysis(
        topic="labor_plan",
        title="Labor plan by hour",
        headline=head,
        sections=sections,
        sources=[Source(kind="plan", title="Labor plan v2 (proposed rates)")],
    )


def rotation(tw: StationOpsTwin, text: str = "") -> Analysis:
    co = tw.closeout
    if not co.rotation:
        return Analysis(
            topic="rotation",
            title="Shift rotation",
            headline="Tomorrow's rotation hasn't run yet — it runs with the plan (18:00) and can be re-run.",
        )
    path = next(
        (
            p
            for p in (
                "stow",
                "pick",
                "induct",
                "container_building",
                "auto_induct_loader",
                "sort_problem_solve",
            )
            if p.replace("_", " ") in text or p in text
        ),
        None,
    )
    rows = co.rotation
    blocked = (
        [r for r in rows if path and path in r["disallowed_paths"]]
        if path
        else [r for r in rows if r["disallowed_paths"]]
    )
    untrained = [r for r in rows if path and path not in r["trained_paths"]] if path else []
    st_ = co.rotation_stats
    head = (
        f"Rotation compliance {st_.get('compliance', 0):.0%} ({st_.get('filled', 0)}/{st_.get('slots', 0)} slots filled, "
        f"{st_.get('unfilled', 0)} unfilled, solver {st_.get('solver')}). "
        + (
            f"{len(blocked)} associate(s) can't do {path} tomorrow (heavy-path rule), {len(untrained)} aren't trained on it."
            if path
            else f"{len(blocked)} associate(s) have disallowed paths."
        )
    )
    pri = Counter(r["rotation_priority"] for r in rows)
    return Analysis(
        topic="rotation",
        title="Shift rotation",
        headline=head,
        sections=[
            Section(
                title="Why (rule)",
                lines=[
                    f"a heavy path on ≥{tw.config.labor_plan.heavy_days_disallow} of the last 3 days is disallowed (proposed)",
                    f"priority: {pri['High']} High, {pri['Low']} Low, {pri['None']} None",
                ],
            ),
            Section(
                title="Disallowed (counts by path)",
                lines=[
                    f"{p}: {n}"
                    for p, n in Counter(
                        x for r in rows for x in r["disallowed_paths"]
                    ).most_common()
                ]
                or ["none"],
            ),
        ],
        sources=[Source(kind="rotation", title=f"{len(rows)} associates")],
    )


def work_items(tw: StationOpsTwin) -> Analysis:
    s = tw.work_items.summary()
    expired = [w for w in tw.work_items.items if w["state"] == "expired"]
    by_cat = Counter(w["category"] for w in expired)
    head = (
        f"{s['expired_today']} work item(s) expired today, {s['completed_today']} completed, "
        f"{s['pending']} pending ({s['high_priority']} high priority)."
    )
    return Analysis(
        topic="work_items",
        title="Work items",
        headline=head,
        sections=[
            Section(
                title="Expired by category",
                lines=[f"{c}: {n}" for c, n in by_cat.most_common()] or ["none"],
            ),
            Section(
                title="Expired items",
                lines=[
                    f"{w['created_clock']} {w['title']} (expired {w['expires_clock']})"
                    for w in expired[-10:]
                ]
                or ["none"],
            ),
            Section(title="Pending now", lines=_todo(tw, set()) or ["nothing pending"]),
        ],
        sources=[Source(kind="work_items", title=f"{len(tw.work_items.items)} items")],
    )


def plan_actual(tw: StationOpsTwin, text: str = "") -> Analysis:
    pva = plan_vs_actual(tw)
    rows = [r for r in pva["intervals"] if r["induct_actual"] is not None]
    at = re.search(r"\b(\d{1,2}):?(\d{2})\b", text)
    if at and rows:
        target = int(at.group(1)) * 60 + int(at.group(2))
        hour = [r for r in rows if target <= r["start"] < target + 60] or [
            min(rows, key=lambda r: abs(r["start"] - target))
        ]
    else:
        hour = rows[-4:]

    def tot(key):
        return sum((r[key] or 0) for r in hour)

    head = (
        f"{hour[0]['label'].split('–')[0]}–{hour[-1]['label'].split('–')[1]}: induct {tot('induct_actual'):,.0f} vs plan "
        f"{tot('induct_planned'):,.0f}, stow {tot('stow_actual'):,.0f} vs {tot('stow_planned'):,.0f}, receive "
        f"{tot('receive_actual'):,.0f} vs {tot('receive_planned'):,.0f}."
        if hour
        else "No actuals yet."
    )
    return Analysis(
        topic="plan_actual",
        title="Plan vs. actual",
        headline=head,
        sections=[
            Section(
                title="15-minute intervals",
                lines=[
                    f"{r['label']}: induct {r['induct_actual']} / {r['induct_planned']}, stow {r['stow_actual']} / {r['stow_planned']}, "
                    f"pick {r['pick_actual']} / {r['pick_planned']}"
                    for r in hour
                ],
            ),
        ],
        sources=[Source(kind="plan", title="Plan vs. actual grid")],
    )


def fingers(tw: StationOpsTwin) -> Analysis:
    v = stow_v2(tw)
    head = "; ".join(
        f"{f['machine']} {f['buffer']}/{f['bay_capacity']} in buffer, {f['full_bay_events']} full-bay diversion(s)"
        for f in v["fingers"]
    )
    return Analysis(
        topic="fingers",
        title="Auto-divert fingers",
        headline=head + ".",
        sections=[
            Section(
                title="Clusters",
                lines=[
                    f"{c['cluster']}: stowed {c['stowed']}/{c['planned']} ({(c['stow_plan'] or 0):.0%}), buffered {c['stow_buffered']}, jackpot {c['jackpot_buffered']}, {c['active_stowers']} stowers"
                    for c in v["clusters"]
                ],
            ),
        ],
        sources=[Source(kind="finger", title="Stow buffer by finger")],
    )


def departures(tw: StationOpsTwin) -> Analysis:
    """Swipe to finish = departure (owner-described, 2026-11-18)."""
    tol = tw.config.dispatch.otd_tolerance_minutes * 60
    now = tw.env.now
    left = [r for r in tw.routes if r.left_at is not None]
    on_time = [
        r for r in left if r.departed_at is not None and r.departed_at <= r.planned_depart + tol
    ]
    pending = [r for r in left if r.swipe_pending]
    late_swipe = [
        r
        for r in left
        if r.departed_at is not None
        and r.departed_at - r.left_at > 60
        and r.departed_at > r.planned_depart + tol
    ]
    head = (
        f"{len(on_time)} of {len(left)} routes that left the yard swiped to finish within their "
        f"wave. A route counts as departed only when its driver has scanned every cart and "
        f"swiped to finish; until then it stays staged, and after its "
        f"{tw.config.dispatch.wave_minutes:.0f}-min wave ends it is a late departure (OTD)."
    )
    if pending:
        head += f" {len(pending)} van(s) are out with no swipe yet."
    lines = [
        f"{r.route_id} (wave {r.wave + 1}, {clock(r.wave_start / 60)}–{clock(r.planned_depart / 60)}): "
        f"left {clock(r.left_at / 60)}, "
        + (
            f"no swipe yet ({(now - r.left_at) / 60:.0f} min)"
            if r.swipe_pending
            else f"swiped {clock(r.departed_at / 60)}"
        )
        + (" — reminded" if r.swipe_reminded_at is not None else "")
        for r in (pending + late_swipe)[:12]
    ]
    sections = [
        Section(title="Left the yard without swiping to finish", lines=lines or ["none"]),
    ]
    dec = decisions(tw, {"notify_swipe_finish"})
    if dec:
        sections.append(Section(title="What was done", lines=dec[-8:]))
    todo = [f"remind {r.route_id}'s driver to swipe to finish" for r in pending[:6]]
    if todo:
        sections.append(Section(title="What to do now", lines=todo))
    return Analysis(
        topic="departures",
        title="Departures — swipe to finish",
        headline=head,
        sections=sections,
        sources=[Source(kind="metric", title="Swipe-to-finish compliance / OTD")],
    )


def flow_balance(tw: StationOpsTwin) -> Analysis:
    """Induct vs. stow flow and the loaders' levers (owner-described)."""
    s = tw.config.settings
    m = engine.compute(tw)
    fb = m["flow_balance"]["inputs"]
    ratio = m["flow_balance"]["value"]
    wip = fb["stow_wip"]
    head = (
        f"Induct FPH {fb['induct_fph']:,} vs Stow FPH {fb['stow_fph']:,}"
        + (f" (ratio {ratio:.2f})" if ratio is not None else "")
        + f"; Stow WIP {wip} min against the {s.stow_wip_lower_min:g}–{s.stow_wip_upper_min:g} "
        f"band. Loaders are on the {tw.induct_mix} mix at pace x{tw.induct_pace:g}; "
        f"{len(tw.flow_actions)} flow-balance ask(s) to the loaders today."
    )
    how = [
        "Induct below stow (stowers waiting, WIP falling under the lower threshold): ask the "
        "induct loaders to load more smalls than mediums/OVs — more packages per hour — and go "
        "back to the regular mix once WIP is in band.",
        "Induct above stow (WIP climbing over the upper threshold): ask the loaders to slow "
        "down; stopping a belt is the last resort — it is a downtime stop and costs induct time "
        "downstream.",
    ]
    acts = [
        f"{a['clock']}: {a['action'].replace('_', ' ')} — {a['detail']} (WIP {a['wip']} min)"
        for a in tw.flow_actions[-10:]
    ]
    return Analysis(
        topic="flow_balance",
        title="Flow balance (induct vs. stow)",
        headline=head,
        sections=[
            Section(title="How the floor balances flow", lines=how),
            Section(title="What was done", lines=acts or ["No flow-balance asks yet today."]),
        ],
        sources=[Source(kind="metric", title="Flow balance / Stow WIP")],
    )


def noncon(tw: StationOpsTwin) -> Analysis:
    v = stow_v2(tw)["nc"]
    k = tw.counters
    head = (
        f"{k['inducted_nc']:,} non-conveyable package(s) inducted on the NC flexi belt today; "
        f"{v['cage']} waiting in the NC cage. Non-conveyables (heavy, bulky or unsuitable for "
        "the belt) are inducted by hand, sorted in the cage by cluster and zone range, and "
        "stowed manually."
    )
    return Analysis(
        topic="noncon",
        title="Non-conveyables (NC)",
        headline=head,
        sections=[
            Section(
                title="NC cage by zone range",
                lines=[f"{z}: {n}" for z, n in sorted(v["by_zone_range"].items())] or ["empty"],
            ),
            Section(title="NC stowers", lines=v["stowers"] or ["none on the floor"]),
        ],
        sources=[Source(kind="metric", title="NC line / NC cage")],
    )


def aisles(tw: StationOpsTwin) -> Analysis:
    v = stow_v2(tw)
    aps = v["aisles_per_stower"]
    rule = v["aisle_rule"]
    head = (
        f"{len(v['aisles'])} active aisles, {len(v['stow_assignment'])} stowers"
        + (f" — {aps:.1f} aisles per stower" if aps else "")
        + f" (rule: {rule['max']}, at least {rule['min']}). Two facing zones share an aisle and "
        "its hamper (e.g. B1 + B2); cluster B runs as two parallel sides, B1–B34 and B35–B68."
    )
    busiest = sorted(v["aisles"], key=lambda a: -a["hamper"])[:6]
    return Analysis(
        topic="aisles",
        title="Aisles & stower coverage",
        headline=head,
        sections=[
            Section(
                title="Fullest hampers",
                lines=[
                    f"{a['aisle']} ({a['side']}): {a['hamper']} waiting, stowers "
                    f"{', '.join(a['stowers']) or '—'}"
                    for a in busiest
                ],
            ),
            Section(
                title="Assignments",
                lines=[
                    f"{x['login']}: {', '.join(x['aisles'])}" for x in v["stow_assignment"][:12]
                ],
            ),
        ],
        sources=[Source(kind="plan", title="Stow assignment")],
    )


def fast_start(tw: StationOpsTwin) -> Analysis:
    fs = tw.fast_start()
    win = tw.config.settings.fast_start_minutes
    head = (
        f"Induct fast start: {fs['met']} of {fs['total']} belt(s) inducted their first package "
        f"within {win:.0f} min of induct start ({clock(tw.config.induct.start_minute)})."
        if fs["total"]
        else f"Induct starts at {clock(tw.config.induct.start_minute)}; each belt has "
        f"{win:.0f} min to induct its first package."
    )
    return Analysis(
        topic="fast_start",
        title="Induct fast start",
        headline=head,
        sections=[
            Section(
                title="By belt",
                lines=[
                    f"{r['line']}: first package {r['first_scan'] or '—'}"
                    + (f" (+{r['minutes_after_start']} min)" if r["minutes_after_start"] else "")
                    + f" — {r['status']}"
                    for r in fs["lines"]
                ]
                or ["induct has not started"],
            )
        ],
        sources=[Source(kind="metric", title="Induct fast start")],
    )


def sequencing(tw: StationOpsTwin) -> Analysis:
    c = tw.config
    req, done = tw.sequencing_requested_at, tw.sequenced_at
    head = (
        f"Induct ends at {clock(tw.induct_end / 60)}: the supervisor then requests sequencing — "
        "every package gets a driver and a route code and the wave plan is built — and pick & "
        f"stage starts at {clock(tw.cutoff / 60)} ({c.cycle.sequencing_minutes:.0f} min later)."
    )
    lines = [
        f"sequencing requested {clock(req / 60)}" if req is not None else "not requested yet",
        f"sequencing done / pick & stage started {clock(done / 60)}"
        if done is not None
        else "pick & stage not started yet",
        f"stowers drain the buffer until {clock(tw.drain_deadline() / 60)}",
    ]
    if tw.cutoff_extension_minutes:
        lines.append(f"induct extended {tw.cutoff_extension_minutes:.0f} min (sequencing later)")
    return Analysis(
        topic="sequencing",
        title="Induct end, sequencing and pick start",
        headline=head,
        sections=[Section(title="Today", lines=lines)],
        sources=[Source(kind="plan", title="OPS clock")],
    )


def trip(tw: StationOpsTwin, text: str = "") -> Analysis | None:
    from app.simulation.station_ops.tracking import trip_tracking

    m = re.search(r"\b(lh-[a-z0-9]+)\b", text.lower())
    if not m:
        return None
    t = trip_tracking(tw, m.group(1).upper())
    if t is None:
        return None
    head = (
        f"{t['trip_id']} from {t['origin']}: {t['status']}"
        + (f" at {t['location']}" if t["location"] else "")
        + f", ETA {t['eta']}"
        + (f" ({t['known_delay_minutes']:.0f} min late)" if t["known_delay_minutes"] else "")
        + f"; {t['volume']} packages in {t['containers']} container(s)."
    )
    return Analysis(
        topic="trip",
        title=f"Trip {t['trip_id']}",
        headline=head,
        sections=[
            Section(
                title="Stops",
                lines=[
                    f"{x['from']} → {x['to']} ({x['mode']}): planned {x['planned_depart']}–"
                    f"{x['planned_arrive']}, expected {x['expected_depart']}–{x['expected_arrive']}"
                    for x in t["legs"]
                ],
            ),
            Section(
                title="Weather on the route (forecast · prediction)",
                lines=[a["text"] for a in t["weather"]["alerts"]]
                + ([f"delay risk: {t['weather']['risk']['text']}"] if t["weather"]["risk"] else [])
                or ["no weather on the remaining route"],
            ),
            Section(
                title="Timeline",
                lines=[
                    f"{e['clock']} {e['event']} @ {e['place']}"
                    + (f" ({e['duration_minutes']} min)" if e["duration_minutes"] else "")
                    for e in t["timeline"][-10:]
                ]
                or ["no events yet"],
            ),
        ],
        sources=[Source(kind="truckfile", title=f"Trip {t['trip_id']} (announced ETA)")],
    )


def weather(tw: StationOpsTwin, text: str = "") -> Analysis:
    """Weather updates & forecast for the linehaul network (synthetic model)."""
    from app.simulation.station_ops.tracking import trips_overview
    from app.simulation.station_ops.weather import weather_view

    w = weather_view(tw, 12)
    st_now = w["station"]["now"]
    at_risk = [
        t
        for t in trips_overview(tw, "today")
        if t["weather_risk"] and t["status"] not in ("Arrived", "In Yard", "Unloading", "Cancelled")
    ]
    worst_x = max(
        w["crossings"], key=lambda x: (x["worst"]["risk_severity"], x["worst"]["wave_m"] or 0)
    )
    head = (
        f"At the station now: {st_now['condition'].lower()}, wind {st_now['wind_kph']} km/h "
        f"(gusts {st_now['gust_kph']}). Worst crossing in the next 12 h: {worst_x['crossing']} — "
        f"{(worst_x['worst']['sea_state'] or '').lower()} sea, waves {worst_x['worst']['wave_m']} m "
        f"at {worst_x['worst']['clock']} ({worst_x['worst']['sailing_risk'].lower()}). "
        f"{len(at_risk)} inbound linehaul(s) with weather risk on their route."
    )
    station = [
        f"{h['clock']}: {h['condition'].lower()}, {h['temp_c']}°C, wind {h['wind_kph']}/"
        f"{h['gust_kph']} km/h, rain {h['rain_mm_h']} mm/h"
        for h in w["station"]["hourly"][2::3]
    ]
    xs = [
        f"{x['crossing']}: now {(x['now']['sea_state'] or '').lower()} ({x['now']['wave_m']} m, "
        f"{x['now']['sailing_risk'].lower()}); worst {x['worst']['wave_m']} m at "
        f"{x['worst']['clock']}; next sailings {', '.join(x['next_sailings']) or '—'}"
        for x in w["crossings"]
    ]
    trips = [
        f"{t['trip_id']} ({t['origin']}, ETA {t['eta']}): {t['weather_risk']['text']}"
        + (f" — {t['alerts'][0]['text']}" if t["alerts"] else "")
        for t in at_risk
    ] or ["no inbound linehaul has weather on its remaining route"]
    return Analysis(
        topic="weather",
        title="Weather updates & forecast",
        headline=head,
        sections=[
            Section(title="Station forecast", lines=station),
            Section(title="Ferry crossings", lines=xs),
            Section(title="Linehauls at risk (prediction · proposed heuristic)", lines=trips),
            Section(title="Warnings", lines=[x["text"] for x in w["warnings"]] or ["none"]),
        ],
        sources=[Source(kind="forecast", title="Synthetic weather model (not a live forecast)")],
    )


def status_counts(tw: StationOpsTwin) -> dict[str, int]:
    t = st.tree(tw, by="cycle")
    return {g["group"]: sum(g[c] for c in t["columns"]) for g in t["groups"]}


# --- v2.3: who does what, TPH, wave progress ------------------------------------------------


def who_does_what(tw: StationOpsTwin) -> Analysis:
    """What the agents do on their own, what needs approval, and what only
    people on the floor can do — plus the floor instructions open now."""
    from app.simulation.station_ops.action_policy import table

    rows = table()
    by = {c: [r for r in rows if r["class"] == c] for c in ("auto", "system", "floor")}
    ft = tw.floor_tasks.view()
    s = ft["summary"]
    head = (
        f"{len(by['auto'])} kinds of action the agents do on their own, {len(by['system'])} "
        f"that need a person's approval, and {len(by['floor'])} physical ones that only people "
        f"on the floor can do. Floor instructions today: {s['to_do']} to do, {s['done']} done, "
        f"{s['expired']} expired; effect seen after {s['effect_seen']}, not seen after "
        f"{s['effect_not_seen']}."
    )
    open_ = [
        f"{t['id']} {t['title']} (since {t['created_clock']})" for t in tw.floor_tasks.open_items()
    ]
    checked = [
        f"{t['id']} {t['title']}: {t['verify']['label']} {t['verify']['before']} → "
        f"{t['verify']['after']} ({'effect seen' if t['verify']['result'] == 'seen' else 'not seen'})"
        for t in tw.floor_tasks.items
        if (t.get("verify") or {}).get("result") in ("seen", "not_seen")
    ][-6:]
    return Analysis(
        topic="who_does_what",
        title="Who does what: agents, approvals and the floor",
        headline=head,
        sections=[
            Section(
                title="On their own (no approval — nothing is lost if wrong)",
                lines=[r["label"] for r in by["auto"]],
            ),
            Section(
                title="Needs approval (a change to a plan or a system)",
                lines=[f"{r['label']} ({r['system']})" for r in by["system"]],
            ),
            Section(
                title="Physical — approved, then done on the floor before the record changes",
                lines=[f"{r['label']}: {r['steps']}" for r in by["floor"]],
            ),
            Section(title="Floor instructions open now", lines=open_ or ["none"]),
            Section(
                title="Effect checks (observation, not proof of cause)",
                lines=checked or ["none yet"],
            ),
        ],
        sources=[Source(kind="policy", title="Action policy (ADR-0009 amendment, 2026-12-01)")],
    )


def tph(tw: StationOpsTwin) -> Analysis:
    """TPH and sortation headcount from today's numbers (the calculator)."""
    from app.simulation.station_ops import calculators as calc

    d = calc.defaults(tw)
    out = calc.tph_calc(calc.TphIn(**d["tph"]))
    head = (
        f"TPH {out['tph']} = volume {d['tph']['volume']:,.0f} ÷ {out['total_hours']} total hours; "
        f"SPH {out['sph']} on {out['direct_hours']} direct hours. Sortation needs "
        f"{out['sort_hc_required']} heads over a {d['tph']['sort_window_hours']} h sort window."
    )
    return Analysis(
        topic="tph",
        title="TPH & sortation headcount (calculator)",
        headline=head,
        sections=[
            Section(
                title="Headcount by task (volume share ÷ rate × window)",
                lines=[
                    f"{t['task']}: {t['hc']} → {t['hc_required']} (rate {t['rate']:g}/h, "
                    f"{t['share']} volume)"
                    for t in out["tasks"]
                ],
            ),
            Section(
                title="Hours",
                lines=[
                    f"{s['group']}: {s['staff']:g} × {s['hours_each']:g} h = {s['hours']} h"
                    for s in out["staff"]
                ]
                + [f"VET (+) / VTO (−): {out['vet_vto_hours']:g} h"],
            ),
            Section(title="Targets (proposed)", lines=[t["meaning"] for t in out["targets"]]),
        ],
        sources=[
            Source(kind="calculator", title="Calculators → TPH & headcount (editable defaults)")
        ],
    )


def wave_progress(tw: StationOpsTwin) -> Analysis:
    """Pick & stage progress per wave: capacity vs work, at risk or not."""
    from app.simulation.station_ops import calculators as calc

    waves = calc.waves_progress(tw)
    risky = [w for w in waves if w["at_risk"] and not w["done"]]
    head = f"{len(risky)} of {len(waves)} waves at risk" + (
        f": wave {risky[0]['wave'] + 1} is short {abs(risky[0]['difference_minutes']):g} "
        f"picker-minutes (~{risky[0]['routes_at_risk']} route(s) at risk; "
        f"{risky[0]['heads_needed']} heads needed vs {risky[0]['inputs']['staging_hc']})."
        if risky
        else " — every wave fits in the time left."
    )
    return Analysis(
        topic="wave_progress",
        title="Pick & stage progress by wave",
        headline=head,
        sections=[
            Section(
                title="Per wave (capacity = heads × minutes left; work = pick lists × RCT)",
                lines=[
                    f"Wave {w['wave'] + 1}: {w['inputs']['staging_hc']} heads × "
                    f"{w['inputs']['minutes_remaining']:g} min = {w['capacity_minutes']:g} vs "
                    f"{w['inputs']['pick_lists']} lists × {w['inputs']['rct_minutes']:g} = "
                    f"{w['required_minutes']:g} → "
                    + (
                        "done"
                        if w["done"]
                        else f"AT RISK ({w['routes_at_risk']} routes)"
                        if w["at_risk"]
                        else f"ok ({w['routes_ahead']:g} routes ahead)"
                    )
                    for w in waves
                ],
            ),
        ],
        sources=[Source(kind="calculator", title="Calculators → Pick & stage progress")],
    )


# --- v2.4: missing parcels, the PM shift, the next-shift pack -----------------------------


def missing_parcels(tw: StationOpsTwin) -> Analysis:
    """Stow-buffered dwell, missing parcels and where to search."""
    v = tw.dwell.view()
    sm = v["summary"]
    head = (
        f"{sm['flagged']} parcel(s) went missing today (stow buffered {v['threshold_minutes']:g}+ "
        f"min): {sm['missing_open']} still missing, {sm['found']} found by a bag search "
        f"({sm['found_first_search']} first time), {sm['stowed_late']} were only late in the "
        f"hamper, {sm['left_with_wrong_route']} left in another route's bag. "
        f"{v['stow_buffered_now']} parcel(s) stow buffered now (oldest {v['oldest_minutes']:g} min)."
    )
    open_lines = []
    for r in v["items"]:
        if "locator" not in r:
            continue
        loc = r["locator"]
        top = ", ".join(f"{c['bag']} {c['probability']:.0%}" for c in loc["candidates"][:4])
        open_lines.append(
            f"{r['id']} {r['tracking_id']} ({r['aisle']}, in hamper since {r['hamper_clock']}): "
            f"search {', '.join(r['recommended_bags'])} first — {top}; {loc['bags_to_80']} "
            f"bag(s) cover 80 % vs {loc['bags_in_aisle']} in the aisle"
        )
    done = [
        f"{r['id']} {r['tracking_id']}: {r['resolution'] or r['status']}"
        for r in v["items"]
        if "locator" not in r
    ][:8]
    return Analysis(
        topic="missing_parcels",
        title="Missing parcels (stow buffered) and where to look",
        headline=head,
        sections=[
            Section(title="How a parcel goes missing", lines=v["how"]),
            Section(title="Missing now — most likely bags", lines=open_lines or ["none"]),
            Section(title="Resolved today", lines=done or ["none"]),
            Section(
                title="How the bags are ranked",
                lines=[
                    "The parcels that dropped into the same hamper just before it were "
                    "picked up in the same handful; each one's bag is a candidate, weighted "
                    "by how close it was in the hamper (proposed heuristic).",
                    "Searching is physical: approving it issues a floor instruction, and "
                    "the record changes when it is done on the floor.",
                ],
            ),
        ],
        sources=[Source(kind="process", title="Stow-buffered dwell (owner-described, 2026-12-02)")],
    )


def pm_shift(tw: StationOpsTwin) -> Analysis:
    """The PM associate, trucks in the yard with their GTDR, and the handover."""
    v = tw.pm.view()
    a = v["associate"]
    on = v["on_site"]
    trucks = v["trucks"]
    head = (
        f"On site now: {on['supervisors']} supervisor(s), {on['managers']} manager(s), "
        f"{on['pm_associates']} PM associate. The PM associate ({a['login']}, {a['shift']}) is "
        f"{(a['task_detail'] or a['task']).replace('_', ' ')}. {len(trucks)} yard truck(s) today: "
        + ", ".join(
            f"{t['type_label'].split(' (')[0]} {t['eta_clock']} ({t['status'].replace('_', ' ')})"
            for t in trucks
        )
        + "."
    )
    gt = []
    for t in trucks:
        for g in t["gtdr_records"]:
            if not g:
                continue
            ph = "; ".join(
                f"{p['phase']} {p['status']}" + (f" {p['done_clock']}" if p["done_clock"] else "")
                for p in g["phases"]
            )
            gt.append(f"{g['gtdr_id']} {t.get('trip_id') or t['trailer']} ({g['direction']}): {ph}")
    return Analysis(
        topic="pm_shift",
        title="PM shift: yard, GTDR and close-down",
        headline=head,
        sections=[
            Section(
                title="GTDR (outside → inside arriving, inside → outside leaving)",
                lines=gt or ["no trucks yet"],
            ),
            Section(
                title="PM associate's work",
                lines=[
                    f"{c['label']}: {c['done']}/{c['total']} ({c['when']})" for c in v["chores"]
                ],
            ),
            Section(title="Handed over to the next shift", lines=v["handover"] or ["nothing"]),
            Section(
                title="Leaders",
                lines=[
                    f"{s['shift']} {s['start']}–{s['end']}: {s['supervisors']} supervisor(s), "
                    f"{s['managers']} manager(s)"
                    + (f", {s['associates']} associate" if s["associates"] else "")
                    for s in v["leaders"]
                ],
            ),
        ],
        sources=[Source(kind="process", title="PM shift (owner-described, 2026-12-02)")],
    )


def next_shift(tw: StationOpsTwin) -> Analysis | None:
    """The next-shift pack in words."""
    from app.simulation.station_ops.next_shift import pack

    if tw.closeout.plan is None:
        return None
    p = pack(tw)
    v = p["volume"]
    calc = p["calculators"] or {}
    tph = (calc.get("tph") or {}).get("result", {})
    head = (
        f"Next shift {p['date']}: OFD {v['ofd_volume']:,} parcels "
        f"({v['already_on_floor'] + v['arrived_on_trailer']:,} already here, "
        f"{v['linehaul_at_risk']:,} at risk of arriving late). Plan v{p['plan_version']} is "
        f"{p['plan_status']}; planned TPH {tph.get('tph', '—')}. {len(p['risks'])} risk(s), "
        f"{sum(1 for r in p['risks'] if r['severity'] == 'high')} high. The full pack is a PDF "
        "on the Next shift page."
    )
    return Analysis(
        topic="next_shift",
        title="The next shift",
        headline=head,
        sections=[
            Section(
                title="Risks and mitigations",
                lines=[
                    f"[{r['severity']}] {r['risk']}: {r['detail']} → {r['mitigation']}"
                    for r in p["risks"]
                ]
                or ["none"],
            ),
            Section(
                title="Trucks still to come",
                lines=[
                    f"{t['trip_id']} {t['eta']} {t['units']:,} — {t['status']}"
                    for t in p["trucks_to_come"][:10]
                ]
                or ["none"],
            ),
            Section(
                title="Pick & stage by wave (planned pickers)",
                lines=[
                    f"wave {w['wave']} (stage by {w['stage_by']}): "
                    + (f"at risk by {w['routes_at_risk']} route(s)" if w["at_risk"] else "ok")
                    for w in calc.get("progress", [])
                ]
                or ["not computed"],
            ),
        ],
        sources=[
            Source(kind="plan", title=f"Next-shift pack, truckfile v{p['truckfile_version']}")
        ],
    )
