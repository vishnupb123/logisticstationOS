"""Shift knowledge base for the Station Assistant (the "R" in RAG).

Every question is answered against a corpus rebuilt from the live session:
metric definitions and values, today's linehauls and ferry revisions,
tomorrow's truckfile and its revision log, GTDRs, every action and agent
decision (with its rationale), disruptions, notifications, late routes,
driver/VSA records, the sweep log, VET/VTO offers, call-outs, the plan and
the event log. Retrieval is BM25 with a small domain synonym map — local,
deterministic, no embedding model or network needed.

Each document carries its kind, a title and a sim clock so answers can cite
where a fact came from.
"""

import math
import re
from collections import Counter

from pydantic import BaseModel

from app.simulation.station_ops.model import StationOpsTwin, clock
from app.simulation.station_ops.snapshot import METRIC_DEFINITIONS, build_snapshot

_STOP = set(
    "a an the of to in on at for and or is are was were be been it its this that what which who "
    "how why when where did do does we our us you i me my with by from as about any all so up "
    "tell give show explain can could would should please there their them than then".split()
)
SYNONYMS = {
    "dea": ["delivery", "estimate", "accuracy", "rollover", "missed", "attempted"],
    "otd": ["departure", "departed", "late", "depart"],
    "truck": ["linehaul", "trailer", "trip"],
    "trucks": ["linehaul", "trailer", "trip"],
    "truckfile": ["linehaul", "trip", "revision", "ferry"],
    "ferry": ["sailing", "port", "ferry"],
    "ferries": ["ferry", "sailing", "port"],
    "vet": ["voluntary", "extra", "flex", "offer"],
    "vto": ["voluntary", "time", "off", "offer"],
    "associates": ["associate", "labor", "headcount"],
    "staff": ["associate", "labor", "headcount"],
    "volume": ["ofd", "packages", "volume"],
    "tomorrow": ["tomorrow", "plan", "next"],
    "gtdr": ["gtdr", "trailer", "dock", "release"],
    "low": ["missed", "late", "below"],
    "drop": ["missed", "late", "below"],
    "van": ["vsa", "grounded", "driver"],
    "cycle": ["cycle", "pick", "induct", "blocked"],
    "expired": ["expired", "work", "item"],
    "gaylord": ["container", "gaylord"],
    "pallet": ["container", "pallet"],
    "vans": ["vsa", "grounded", "driver"],
    "swipe": ["swipe", "finish", "departed", "carts", "wave"],
    "stf": ["swipe", "finish", "departed"],
    "smalls": ["smalls", "loaders", "flow", "balance", "mix"],
    "loaders": ["loaders", "induct", "flow", "balance"],
    "nc": ["non-conveyable", "flexi", "cage", "manual"],
    "non-conveyable": ["non-conveyable", "flexi", "cage"],
    "aisle": ["aisle", "hamper", "zone", "stower"],
    "sequencing": ["sequencing", "route", "code", "induct", "end"],
}

#: How the station works (owner-described, 2026-11-18) — always in the corpus so
#: the assistant can cite the rule behind a number.
PROCESS_DOCS = [
    (
        "process:stf",
        "Swipe to finish = departure",
        "A route counts as departed only when its driver has scanned every cart of the route and "
        "swiped to finish in the driver app. If the driver forgets, the route stays staged in the "
        "system even if the van is loaded and gone; it changes to departed only at the swipe. A "
        "swipe after the end of the route's wave (each wave is a 20-minute window) is a late "
        "departure and counts against OTD.",
    ),
    (
        "process:sequencing",
        "Induct end, sequencing, pick & stage",
        "Once induct is finished the supervisor requests sequencing: every package gets a driver "
        "and a route code and the wave plan is built. When sequencing is done, pick & stage "
        "starts and induct is blocked for the cycle. Stowers drain the buffer during sequencing.",
    ),
    (
        "process:flow",
        "Flow balance with the induct loaders",
        "When the induct rate falls below the stow rate (stowers waiting, stow WIP falling), the "
        "supervisor asks the induct loaders to load more smalls than mediums and OVs until stow "
        "WIP is back in band, then returns to the regular mix. When induct runs ahead and "
        "stowers cannot keep up, the loaders are asked to slow down, or one belt is stopped until "
        "WIP is back on track; stopping a belt hurts the downstream processes.",
    ),
    (
        "process:nc",
        "Non-conveyables (NC)",
        "Packages unsuitable for the belt (size, weight or item) are inducted manually on a flexi "
        "belt in a separate area, placed in an NC cage, sorted by cluster and zone range (A1–A26, "
        "B1–B34, B35–B68) and stowed manually.",
    ),
    (
        "process:aisles",
        "Aisles, hampers and stower assignments",
        "An aisle has two stow sides with a path in between; two facing zones (for example B1 and "
        "B2) share the aisle and its hamper. One stower is assigned three aisles, or at least two, "
        "depending on volume and associates on the floor.",
    ),
    (
        "process:fast_start",
        "Induct fast start",
        "After induct start each belt has 7 minutes to induct its first package; a belt that "
        "misses it misses induct fast start.",
    ),
    (
        "process:weather",
        "Weather and linehauls",
        "Weather updates and forecasts come from a synthetic weather model (moving rain bands, "
        "wind, fog and gales over the region). Each inbound linehaul is checked against the "
        "forecast along its remaining route at the time it expects to be there: rough or very "
        "rough sea on a ferry crossing means possible delays or likely disruption to sailings, "
        "strong wind and heavy rain slow road legs. The weather risk is a prediction from a "
        "proposed heuristic; it never changes a trip's announced ETA. The Inbound Agent puts a "
        "trip with weather risk on the watch list.",
    ),
    (
        "process:action_policy",
        "Who does what: agents, approvals and the floor",
        "StationOS is a digital record of the station: stow WIP, induct rate and pick progress "
        "are what associates physically do, so no button can change them. The agents send "
        "driver and DSP messages and refresh the truckfile every hour on their own. Changes to "
        "a plan or a system (VET/VTO, cycles, routes, rotation, tomorrow's shift plan) need a "
        "person's approval. Physical changes (moving or swapping associates, loading more "
        "smalls, slowing the loaders, stopping a belt, opening a spare line, sweeps) become "
        "floor instructions: the record changes once a supervisor marks them done on the floor, "
        "and 15 minutes later StationOS checks whether the expected effect showed in the data. "
        "Asking the assistant to fix something gives a recommendation, never a change.",
    ),
    (
        "process:calculators",
        "TPH and pick & stage calculators",
        "TPH is volume divided by total paid hours (all staff plus VET minus VTO); SPH divides "
        "by direct associate hours; hours to bridge a TPH target is volume divided by the target "
        "minus the hours. Each sort task needs its share of the volume divided by rate times "
        "the sort window. Pick heads are routes times route cycle time divided by the pick "
        "window, plus traffic controllers. A wave is at risk when staging heads times minutes "
        "left is less than pick lists left times route cycle time.",
    ),
    (
        "process:missing_parcels",
        "Missing parcels and the bag locator",
        "A parcel that drops into the aisle hamper is stow buffered until a stower scans it and "
        "then the bag. A wrong bag scan is an FSAF and is re-scanned. A small parcel can slip "
        "unscanned into the bag being stowed; after 60 minutes stow buffered it is missing. "
        "StationOS ranks the bags it is most likely in from the parcels that dropped into the "
        "hamper with it, so the most likely bags are searched first (a floor instruction).",
    ),
    (
        "process:pm_shift",
        "PM shift, yard trucks and GTDR",
        "The PM shift has one associate with a supervisor and a manager. The associate does the "
        "GTDR for every truck: arriving, the outside phase then the inside phase; leaving, the "
        "inside phase then the outside phase. Then unloads tomorrow's linehauls that arrive "
        "early, opens bags in locations emptied by pick and stage, refills bags, clears pallets "
        "into the pallet trailer and cardboard into the compactor. Pallet trucks swap trailers "
        "and skip trucks swap the compactor skip. Unfinished work is handed over.",
    ),
    (
        "process:next_shift",
        "Next-shift pack",
        "When the final truckfile is published the whole plan runs at once: headcount and the "
        "staffing options, VET and VTO, rotation and the three calculators for tomorrow. The "
        "next-shift pack adds trucks to come, parcels already on the floor, the PM handover and "
        "the risks with their mitigations; it downloads as a PDF.",
    ),
]


def tokens(text: str) -> list[str]:
    return [t for t in re.findall(r"[a-z0-9]+(?:-[a-z0-9]+)?", text.lower()) if t not in _STOP]


class Doc(BaseModel):
    id: str
    kind: str
    title: str
    text: str
    clock: str | None = None


def build_corpus(tw: StationOpsTwin, loop) -> list[Doc]:  # noqa: C901
    """Caller holds the session lock."""
    docs: list[Doc] = []
    add = docs.append
    snap = build_snapshot(tw, 0)
    c = tw.config
    for key, mt in snap.metrics.items():
        d = METRIC_DEFINITIONS.get(key, {})
        val = mt.value
        shown = "—" if val is None else f"{val * 100:.1f}%" if mt.unit == "ratio" else f"{val:,.1f}"
        add(
            Doc(
                id=f"metric:{key}",
                kind="metric",
                title=f"{d.get('label', key)} = {shown}",
                text=f"{d.get('label', key)} ({key}) is {shown}"
                + (f", target {mt.target}" if mt.target is not None else "")
                + f". Definition ({d.get('status', 'proposed')}): {d.get('formula', '')}",
                clock=snap.clock,
            )
        )
    now = tw.now_minute
    for i, plan in enumerate(c.linehauls):
        t = tw.trips[i]
        add(
            Doc(
                id=f"trip:{plan.trip_id}",
                kind="linehaul",
                title=f"Linehaul {plan.trip_id} ({plan.origin})",
                text=f"Linehaul trip {plan.trip_id} truck from {plan.origin}"
                + (f" via ferry sailing {plan.ferry_sailing}" if plan.via_ferry else " by road")
                + f", {plan.volume} packages, planned {clock(plan.planned_arrival_minute)}, "
                f"known delay {plan.known_delay(now):.0f} min, status {t.status}"
                + (f", arrived {clock(t.arrived_at / 60)} door {t.door}" if t.arrived_at else "")
                + (f", reason {plan.delay_reason}" if plan.delay_reason else ""),
                clock=clock(t.arrived_at / 60) if t.arrived_at else None,
            )
        )
    co = tw.closeout
    for t in co.trips:
        add(
            Doc(
                id=f"tomorrow:{t['trip_id']}",
                kind="truckfile",
                title=f"Tomorrow's truckfile trip {t['trip_id']}",
                text=f"Tomorrow truckfile trip {t['trip_id']} from {t['origin']}"
                + (f" ferry sailing {t['sailing']}" if t["via_ferry"] else " road")
                + f", volume {t['known_volume']}, delay {t['known_delay']:.0f} min"
                + (", cancelled" if t["known_cancelled"] else "")
                + (", added after final" if t["added"] else "")
                + f", last ferry check {t['last_checked'] or 'never'}",
            )
        )
    for x in co.truckfile_log:
        add(
            Doc(
                id=f"rev:{x['clock']}:{x['trip_id']}",
                kind="truckfile",
                title=f"Truckfile revision {x['trip_id']}",
                text=f"Truckfile revision for tomorrow: {x['trip_id']} {x['field']} {x['before']} → "
                f"{x['after']} because {x['why']}, learned via {x['how']}"
                + (f", after the final truckfile (v{x['version']})" if x["after_final"] else ""),
                clock=x["clock"],
            )
        )
    for g in co.gtdr:
        add(
            Doc(
                id=f"gtdr:{g['gtdr_id']}",
                kind="gtdr",
                title=f"{g['gtdr_id']} Global Trailer Dock and Release",
                text=f"GTDR (global trailer dock and release) {g['gtdr_id']} "
                f"{g['direction'].replace('_', ' ')} trailer {g['trailer']} {g['place']} scheduled "
                f"{g['scheduled']} actual {g['actual']} delay {g['delay_minutes']} min, "
                f"{g['units']} units, {g['pallets']} pallets, seal {g['seal']}: {g['reason']}; "
                f"status {g['status']}",
                clock=g["opened_clock"],
            )
        )
    for o in co.offers:
        add(
            Doc(
                id=f"offer:{o['type']}:{o['login']}",
                kind="offer",
                title=f"{o['type'].upper()} offer to {o['login']}",
                text=f"{o['type'].upper()} offer for tomorrow to associate {o['login']} at "
                f"{o['offered_clock']} by {o['source']}: {o['status']}"
                + (f" at {o['responded_clock']}" if o["responded_clock"] else ""),
                clock=o["offered_clock"],
            )
        )
    for x in co.callouts:
        add(
            Doc(
                id=f"callout:{x['login']}",
                kind="offer",
                title=f"Call-out {x['login']}",
                text=f"Associate {x['login']} called out for tomorrow",
                clock=x["clock"],
            )
        )
    for t in co.tasks:
        add(
            Doc(
                id=f"task:{t['id']}",
                kind="closeout",
                title=f"{t['owner'].title()} task: {t['title']}",
                text=f"Close-out {t['owner']} task {t['title']} ({t['status']})"
                + (f": {t['result']}" if t["result"] else ""),
                clock=t.get("finished_clock") or t["created_clock"],
            )
        )
    for a in tw.applied:
        add(
            Doc(
                id=f"applied:{a['minute']:.2f}:{a['kind']}",
                kind="action",
                title=f"{a['kind'].replace('_', ' ')} ({a['source']})",
                text=f"Action {a['kind'].replace('_', ' ')} by {a['source']}: {a['effect']}",
                clock=a["clock"],
            )
        )
    for a in loop.actions[-300:]:
        add(
            Doc(
                id=f"agent:{a.id}",
                kind="agent",
                title=f"{a.agent_label}: {a.risk.risk_type.replace('_', ' ')} ({a.status})",
                text=f"{a.agent_label} saw {a.risk.summary} Decision ({a.kind}, {a.status}): "
                f"{a.chosen or 'none'}. {a.rationale} " + " ".join(a.applied_effects),
                clock=a.clock,
            )
        )
    for d in tw.disruptions_seen:
        add(
            Doc(
                id=f"disruption:{d['clock']}:{d['kind']}",
                kind="disruption",
                title=f"{d['kind'].replace('_', ' ')} at {d['clock']}",
                text=f"Disruption {d['kind'].replace('_', ' ')} target {d['target']} magnitude "
                f"{d['magnitude']} from {d['clock']}",
                clock=d["clock"],
            )
        )
    for n in tw.notifications[-200:]:
        add(
            Doc(
                id=f"notification:{n['id']}",
                kind="notification",
                title=n["title"],
                text=f"Notification to {n['audience']}: {n['title']}. {n['message']}",
                clock=n["clock"],
            )
        )
    for r in tw.routes:
        if r.departed_at is not None and r.departed_at > r.planned_depart:
            add(
                Doc(
                    id=f"route:{r.route_id}",
                    kind="route",
                    title=f"{r.route_id} departed late",
                    text=f"Route {r.route_id} ({r.dsp}) departed {clock(r.departed_at / 60)}, "
                    f"{(r.departed_at - r.planned_depart) / 60:.0f} min late (planned "
                    f"{clock(r.planned_depart / 60)}), {r.not_attempted} not attempted",
                    clock=clock(r.departed_at / 60),
                )
            )
    for w in tw.work_items.items[-300:]:
        add(
            Doc(
                id=f"work:{w['id']}",
                kind="work_item",
                title=f"Work item {w['id']}: {w['title']}",
                text=f"Work item {w['category']} {w['process']} {w['title']} owner {w['owner']} "
                f"started by {w['started_by']} state {w['state']} expires {w['expires_clock']}"
                + (f" resolution {w['resolution']}" if w["resolution"] else ""),
                clock=w["created_clock"],
            )
        )
    for x in tw.cycle_changes:
        add(
            Doc(
                id=f"cycle:{x['clock']}:{x['action']}",
                kind="cycle",
                title=f"Cycle action {x['action'].replace('_', ' ')}",
                text=f"Cycle pick start induct blocked action {x['action'].replace('_', ' ')} "
                + " ".join(f"{k} {v}" for k, v in x.items() if k not in ("clock", "action")),
                clock=x["clock"],
            )
        )
    for o in co.opportunities.items:
        add(
            Doc(
                id=f"opp:{o['id']}",
                kind="offer",
                title=f"{o['type']} opportunity {o['id']} {o['frame']}",
                text=f"{o['type']} opportunity for tomorrow {o['frame']} time frame {o['time_frame']} "
                f"posted {o['posted_clock']} by {o['source']}, sign-up window {o['status']} until "
                f"{o['window_close_clock']}: {len(o['submitted'])} submitted, {len(o['accepted'])} accepted "
                f"of {o['headcount']} headcount",
                clock=o["posted_clock"],
            )
        )
    for r in tw.network_missorts[-100:]:
        add(
            Doc(
                id=f"nm:{r['id']}",
                kind="quality",
                title=f"Network missort {r['id']}",
                text=f"Network missort {r['reason'].replace('_', ' ')} from trip {r['trip']} container "
                f"{r['container']} status {r['status'].replace('_', ' ')}",
            )
        )
    for s in tw.sweep_log:
        add(
            Doc(
                id=f"sweep:{s['clock']}:{s['route_id']}",
                kind="sweep",
                title=f"Sweep {s['aisle']} → {s['outcome']}",
                text=f"Sweep found {s['packages']} {s['route_id']} package(s) in aisle {s['aisle']} "
                f"({', '.join(s['reasons'])}): {s['outcome'].replace('_', ' ')}",
                clock=s["clock"],
            )
        )
    for pid, title, text in PROCESS_DOCS:
        add(Doc(id=pid, kind="process", title=title, text=text))
    for f in tw.flow_actions:
        add(
            Doc(
                id=f"flow:{f['clock']}:{f['action']}",
                kind="flow",
                title=f"Flow balance: {f['action'].replace('_', ' ')}",
                text=f"Flow balance loaders {f['action'].replace('_', ' ')} {f['detail']} stow WIP "
                f"{f['wip']} min",
                clock=f["clock"],
            )
        )
    for r in tw.routes:
        if r.left_at is not None and (r.swipe_pending or r.departed_at - r.left_at > 60):
            add(
                Doc(
                    id=f"stf:{r.route_id}",
                    kind="route",
                    title=f"{r.route_id} swipe to finish",
                    text=f"{r.route_id} van left the yard {clock(r.left_at / 60)} with every cart "
                    "scanned; swipe to finish "
                    + (
                        "still pending (route staged)"
                        if r.swipe_pending
                        else f"at {clock(r.departed_at / 60)}"
                    )
                    + f"; wave ends {clock(r.planned_depart / 60)}",
                    clock=clock(r.left_at / 60),
                )
            )
    for e in list(tw.events)[-200:]:
        add(
            Doc(
                id=f"event:{e['minute']:.2f}:{e['kind']}",
                kind="event",
                title=e["message"][:80],
                text=f"{e['kind']}: {e['message']}",
                clock=e["clock"],
            )
        )
    return docs


class Index:
    def __init__(self, docs: list[Doc]):
        self.docs = docs
        self.toks = [tokens(d.title + " " + d.text) for d in docs]
        self.df: Counter = Counter()
        for t in self.toks:
            self.df.update(set(t))
        self.avg = sum(len(t) for t in self.toks) / max(1, len(self.toks))

    def search(self, query: str, k: int = 6, kinds: set[str] | None = None) -> list[Doc]:
        q = tokens(query)
        q += [s for w in list(q) for s in SYNONYMS.get(w, [])]
        n = len(self.docs)
        scored = []
        for doc, toks in zip(self.docs, self.toks, strict=True):
            if kinds and doc.kind not in kinds:
                continue
            tf = Counter(toks)
            score = 0.0
            for w in set(q):
                if w not in tf:
                    continue
                idf = math.log(1 + (n - self.df[w] + 0.5) / (self.df[w] + 0.5))
                f = tf[w]
                score += idf * f * 2.2 / (f + 1.2 * (0.25 + 0.75 * len(toks) / self.avg))
            if score > 0:
                scored.append((score, doc))
        scored.sort(key=lambda x: -x[0])
        return [d for _, d in scored[:k]]
