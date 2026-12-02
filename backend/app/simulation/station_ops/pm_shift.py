"""The PM shift and the yard after pick & stage (v2.4, owner-described 2026-12-02).

Who is on the floor: one PM associate with a supervisor and a manager (the
night/sort shift has at least two supervisors and a manager; the morning
shift one supervisor and one manager — different people). The leader rota
is `config.pm_shift.leaders`; times are proposed.

The PM associate's work, most urgent first:
1. **GTDR** — every truck that arrives or leaves goes through two phases.
   Arriving: the *outside* phase (yard, gate, docking, restraint), then the
   *inside* phase (dock door, seal, trailer check). Leaving: *inside* first
   (load secured, door closed, new seal), then *outside* (restraint off,
   walk-around, release, gate out). The checklist items are a generic one
   built from public yard-safety guidance — replace them with the site's
   own GTDR procedure (OPEN_QUESTIONS Q32).
2. Unloading tomorrow's linehauls that arrive today (some do, with no fixed
   pattern) — their parcels wait on the floor for tomorrow's cycle.
3. During pick & stage: re-opening the bag locations emptied by pick.
4. After pick & stage: refilling bags, clearing empty pallets into the
   pallet trailer, cardboard into the compactor.

Trucks keep arriving at any time: tomorrow's linehauls, the pallet truck
(drops an empty trailer, takes the loaded one) and the skip truck (swaps
the full compactor skip). Whatever the associate can't finish is handed
over to the next shift. Synthetic, seeded; no real carrier is contacted.
"""

from __future__ import annotations

import math
import random
from typing import TYPE_CHECKING

if TYPE_CHECKING:  # pragma: no cover
    from app.simulation.station_ops.model import StationOpsTwin

# --- GTDR checklists (generic, proposed — not a site SOP) ------------------------------------

_IN_OUTSIDE = [
    "Gate check-in: trailer and seal number match the truckfile / booking",
    "Driver in hi-vis, sent to the driver waiting area",
    "Trailer reversed onto the assigned door with a banksman",
    "Trailer parking brake on, engine off",
    "Wheel chocks / trailer restraint applied; keys handed over",
    "Arrival time recorded",
]
_IN_INSIDE = [
    "Restraint confirmed from inside (light green) before opening",
    "Dock door opened, leveller deployed",
    "Seal checked against the record, then cut — seal number logged",
    "Trailer floor and load checked before entry (stable, no damage)",
    "Units / pallets recorded at unload",
]
_OUT_INSIDE = [
    "Trailer empty, or load secured (straps / load bars)",
    "Leveller stored, dock door closed",
    "New seal applied and seal number logged",
    "Release paperwork completed",
]
_OUT_OUTSIDE = [
    "Restraint released / chocks removed",
    "Keys returned to the driver",
    "Walk-around: doors shut, lights, coupling; no one near the trailer",
    "Driver signs the release; departure time recorded",
    "Gate check-out",
]
_SKIP_INSIDE_IN = [
    "Compactor stopped and isolated (lock-out) before the swap",
    "Skip area clear of people and pallets",
    "Full skip weight / fill level recorded",
]
_SKIP_INSIDE_OUT = [
    "Empty skip positioned and locked to the compactor",
    "Compactor isolation removed and test-cycled",
]

TRUCK_TYPES = {
    "next_day_linehaul": "Tomorrow's linehaul (arrived a day early)",
    "pallet_truck": "Pallet truck (drops an empty trailer, takes the loaded one)",
    "skip_truck": "Skip truck (swaps the compactor skip)",
}


def _clock(minute: float) -> str:
    m = int(round(minute))
    day, m = divmod(m, 1440)
    label = f"{m // 60:02d}:{m % 60:02d}"
    return label if day == 0 else f"{label}+{day}d"


def _phases(truck_type: str, flow: str) -> list[dict]:
    if truck_type == "skip_truck":
        inside = _SKIP_INSIDE_IN if flow == "inbound" else _SKIP_INSIDE_OUT
    else:
        inside = _IN_INSIDE if flow == "inbound" else _OUT_INSIDE
    outside = _IN_OUTSIDE if flow == "inbound" else _OUT_OUTSIDE
    seq = [("outside", outside), ("inside", inside)]
    if flow == "outbound":
        seq.reverse()
    return [
        {
            "phase": ph,
            "label": f"{ph.capitalize()} phase",
            "items": list(items),
            "status": "pending",
            "done_clock": None,
            "by": None,
        }
        for ph, items in seq
    ]


class PmShift:
    def __init__(self, tw: StationOpsTwin):
        self.tw = tw
        self.c = tw.config.pm_shift
        self.env = tw.env
        self.co = tw.closeout
        self._rng = random.Random(f"pm:{tw.config.seed}")
        self.trucks: list[dict] = []
        self.log: list[dict] = []
        self.associate = {
            "login": f"pmassoc{self._rng.randrange(100, 999)}",
            "task": "off_shift",
            "task_detail": None,
            "busy_minutes": 0.0,
            "minutes_by_duty": {},
        }
        self.leaders = self._leaders()
        # chores (counts of work units)
        self.bags_reopened = 0
        self.aisles_refilled: list[str] = []
        self.pallet_stacks_cleared = 0
        self.pallet_stacks_loaded = 0
        self.pallet_trailer_stacks = 0
        self.pallet_stacks_shipped = 0
        self.cardboard_loads_done = 0
        self.compactor_loads = int(self.c.compactor_capacity_loads * self._rng.uniform(0.2, 0.5))
        self.handover: list[str] = []
        self.ended = False
        self.by = "PM associate"
        self._tid = 0
        self._plan_trucks()

    # --- leaders ----------------------------------------------------------------------------

    def _leaders(self) -> list[dict]:
        rng = random.Random(f"leaders:{self.tw.config.seed}")
        out = []
        for sh in self.c.leaders:
            tag = sh.name.split()[0][0].lower()
            people = [
                *(f"sup-{tag}{k + 1}-{rng.randrange(10, 99)}" for k in range(sh.supervisors)),
                *(f"mgr-{tag}{k + 1}-{rng.randrange(10, 99)}" for k in range(sh.managers)),
            ]
            out.append(
                {
                    "shift": sh.name,
                    "start": _clock(sh.start_minute),
                    "end": _clock(sh.end_minute),
                    "start_minute": sh.start_minute,
                    "end_minute": sh.end_minute,
                    "supervisors": sh.supervisors,
                    "managers": sh.managers,
                    "associates": sh.associates,
                    "people": people + ([self.associate["login"]] if sh.associates else []),
                    "duties": sh.duties,
                }
            )
        # the PM associate starts during pick & stage, before the PM leaders arrive
        out.append(
            {
                "shift": "PM associate",
                "start": _clock(self.c.associate_start_minute),
                "end": _clock(self.c.associate_end_minute),
                "start_minute": self.c.associate_start_minute,
                "end_minute": self.c.associate_end_minute,
                "supervisors": 0,
                "managers": 0,
                "associates": 1,
                "people": [self.associate["login"]],
                "duties": "starts during pick & stage: GTDR, bag locations, then close-down",
            }
        )
        return out

    def on_site(self, minute: float) -> dict:
        sup = mgr = assoc = 0
        shifts = []
        for s in self.leaders:
            if s["start_minute"] <= minute < s["end_minute"] and s["shift"] != "PM associate":
                sup += s["supervisors"]
                mgr += s["managers"]
                shifts.append(s["shift"])
        if self.c.associate_start_minute <= minute < self.c.associate_end_minute:
            assoc = 1
        return {"supervisors": sup, "managers": mgr, "pm_associates": assoc, "shifts": shifts}

    # --- trucks ------------------------------------------------------------------------------

    def _plan_trucks(self) -> None:
        rng, c = self._rng, self.c
        k = 0
        sup_end = self.tw.config.closeout.supervisor_end_minute
        revised = {r["trip"] for r in self.co.revisions}
        for i, t in enumerate(self.co.trips):
            if t.get("added") or t["planned_volume"] <= 0 or i in revised:
                continue
            today = 1440 + t["planned_arrival"]  # tomorrow's minute on today's clock
            u = rng.random()
            if c.associate_start_minute <= today < sup_end:
                # planned to arrive this evening: comes about on time (±20 min)
                eta, why = today + rng.uniform(-20, 20), "planned for this evening"
            elif not t["via_ferry"] and u < c.early_trip_probability:
                # no fixed pattern: some trips simply come a day early
                eta, why = rng.uniform(*c.early_arrival_window), "early — no fixed pattern"
            else:
                continue
            k += 1
            self.trucks.append(
                self._truck(
                    "next_day_linehaul",
                    eta,
                    why=why,
                    trailer=t["trailer"] or f"TRL-{rng.randrange(1000, 9999)}",
                    trip_index=i,
                    trip_id=t["trip_id"],
                    origin=t["origin"],
                    units=t["planned_volume"],
                    planned_for=_clock(1440 + t["planned_arrival"]),
                )
            )
        delay = self.co.pallet_delay
        self.trucks.append(
            self._truck(
                "pallet_truck",
                rng.uniform(*c.pallet_truck_window) + delay,
                trailer=f"PT-{rng.randrange(100, 999)}",
                origin="RETURNS-HUB",
                late_minutes=round(delay),
            )
        )
        if rng.random() < c.skip_truck_probability:
            self.trucks.append(
                self._truck(
                    "skip_truck",
                    rng.uniform(*c.skip_truck_window),
                    trailer=f"SKIP-{rng.randrange(100, 999)}",
                    origin="WASTE-DEPOT",
                )
            )
        self.trucks.sort(key=lambda x: x["eta_minute"])
        for n, tr in enumerate(self.trucks, 1):
            tr["id"] = f"YT-{n:02d}"

    def _truck(self, kind: str, eta: float, **kw) -> dict:
        return {
            "id": "",
            "type": kind,
            "type_label": TRUCK_TYPES[kind],
            "eta_minute": round(eta, 1),
            "eta_clock": _clock(eta),
            "status": "expected",
            "arrived_clock": None,
            "departed_clock": None,
            "door": None,
            "units": 0,
            "unloaded": 0,
            "trip_index": None,
            "trip_id": None,
            "origin": None,
            "planned_for": None,
            "late_minutes": 0,
            "why": None,
            "gtdr": [],
            **kw,
        }

    def _truck_proc(self, tr: dict):
        tw = self.tw
        yield self.env.timeout(max(0.0, tr["eta_minute"] * 60 - self.env.now))
        tr["status"] = "in_yard"
        tr["arrived_clock"] = _clock(self.env.now / 60)
        tr["door"] = 1 + self._rng.randrange(tw.config.doors)
        if tr["type"] == "next_day_linehaul":
            t = self.co.trips[tr["trip_index"]]
            t["arrived_early"] = tr["arrived_clock"]
            tr["units"] = t["known_volume"]
        g = self._gtdr(tr, "inbound")
        tw.notify(
            "supervisor",
            "yard_truck",
            "info",
            f"{tr['type_label'].split(' (')[0]} arrived — {tr['trailer']}",
            f"{tr['trailer']} ({tr['origin']}) is in the yard at {tr['arrived_clock']}. "
            f"GTDR {g['gtdr_id']}: outside phase, then inside phase.",
            gtdr_id=g["gtdr_id"],
        )

    def _gtdr(self, tr: dict, flow: str) -> dict:
        direction = {
            ("next_day_linehaul", "inbound"): "inbound_next_day",
            ("next_day_linehaul", "outbound"): "outbound_empty_trailer",
            ("pallet_truck", "inbound"): "inbound_pallet_trailer",
            ("pallet_truck", "outbound"): "outbound_pallet",
            ("skip_truck", "inbound"): "inbound_skip",
            ("skip_truck", "outbound"): "outbound_skip",
        }[(tr["type"], flow)]
        now = self.env.now / 60
        reason = {
            "inbound_next_day": f"tomorrow's linehaul {tr.get('trip_id')} arrived a day early",
            "outbound_empty_trailer": "empty linehaul trailer released",
            "inbound_pallet_trailer": "empty pallet trailer dropped",
            "outbound_pallet": "loaded pallet trailer collected"
            + (f" (carrier {tr['late_minutes']} min late)" if tr.get("late_minutes") else ""),
            "inbound_skip": "skip truck arrived for the compactor skip",
            "outbound_skip": "full skip collected, empty skip left",
        }[direction]
        g = self.co.new_gtdr(
            direction,
            tr["trailer"],
            tr["origin"] or "—",
            tr["eta_minute"],
            now,
            tr.get("units") or 0,
            reason,
            door=tr["door"],
            phases=_phases(tr["type"], flow),
            truck=tr["id"],
        )
        tr["gtdr"].append(g["gtdr_id"])
        return g

    # --- the associate -------------------------------------------------------------------------

    def run(self):
        for tr in self.trucks:
            self.env.process(self._truck_proc(tr))
        yield self.env.timeout(max(0.0, self.c.associate_start_minute * 60 - self.env.now))
        a = self.associate
        a["task"] = "idle"
        end = self.c.associate_end_minute * 60
        while self.env.now < end:
            job = self._next_job()
            if job is None:
                a["task"], a["task_detail"] = "idle", None
                yield self.env.timeout(5 * 60)
                continue
            duty, detail, minutes, done = job
            minutes = max(0.5, min(minutes, (end - self.env.now) / 60))
            a["task"], a["task_detail"] = duty, detail
            yield self.env.timeout(minutes * 60)
            a["busy_minutes"] += minutes
            a["minutes_by_duty"][duty] = round(a["minutes_by_duty"].get(duty, 0) + minutes, 1)
            done()
        a["task"], a["task_detail"] = "off_shift", None
        self.ended = True
        self.handover = self._handover()
        if self.handover:
            self.tw.notify(
                "supervisor",
                "pm_handover",
                "warning",
                "PM associate off shift — work handed over",
                "; ".join(self.handover),
            )
        # trucks keep coming: the PM supervisor does their GTDR until end of shift
        self.by = "PM supervisor"
        sup_end = self.tw.config.closeout.supervisor_end_minute * 60
        while self.env.now < sup_end:
            job = self._next_job(yard_only=True)
            if job is None:
                yield self.env.timeout(5 * 60)
                continue
            yield self.env.timeout(job[2] * 60)
            job[3]()
        self.handover = self._handover()

    def _next_job(self, yard_only: bool = False):
        """The most urgent piece of work right now (GTDR first)."""
        c = self.c
        # 1. GTDR phases for trucks on site
        for tr in self.trucks:
            if tr["status"] not in ("in_yard", "docked", "ready_to_leave"):
                continue
            g = self.co.gtdr_by_id(tr["gtdr"][-1])
            ph = next((p for p in g["phases"] if p["status"] != "done"), None)
            if ph is None:
                continue
            mins = c.gtdr_outside_minutes if ph["phase"] == "outside" else c.gtdr_inside_minutes
            if self.co.drafted_gtdr:
                mins *= 0.75
            return (
                "gtdr",
                f"{g['gtdr_id']} {ph['label'].lower()} — {tr['trailer']}",
                mins,
                lambda tr=tr, g=g, ph=ph: self._phase_done(tr, g, ph),
            )
        # 2. trucks docked: swap the pallet trailer / the skip
        for tr in self.trucks:
            if tr["type"] == "pallet_truck" and tr["status"] == "docked":
                return (
                    "pallet_swap",
                    f"Swap pallet trailers ({self.pallet_trailer_stacks} stacks out)",
                    5,
                    lambda tr=tr: self._pallet_swapped(tr),
                )
            if tr["type"] == "skip_truck" and tr["status"] == "docked":
                return (
                    "skip_swap",
                    f"Swap the compactor skip ({tr['trailer']})",
                    8,
                    lambda tr=tr: self._skip_swapped(tr),
                )
        if yard_only:
            return None
        # 3. unload tomorrow's linehauls that arrived today
        for tr in self.trucks:
            if tr["type"] == "next_day_linehaul" and tr["status"] == "docked":
                left = tr["units"] - tr["unloaded"]
                n = min(left, c.unload_units_per_hour / 6)  # 10-minute chunks
                return (
                    "unload_next_day",
                    f"Unload {tr['trailer']} ({tr['unloaded']:,}/{tr['units']:,})",
                    n / c.unload_units_per_hour * 60,
                    lambda tr=tr, n=n: self._unloaded(tr, n),
                )
        tw = self.tw
        # 3. during pick & stage: re-open bag locations emptied by pick
        emptied = self.bag_locations_emptied()
        if emptied > self.bags_reopened:
            n = min(10, emptied - self.bags_reopened)
            return (
                "reopen_bag_locations",
                f"Open new bags in emptied locations ({self.bags_reopened}/{emptied})",
                n * c.reopen_bag_location_minutes,
                lambda n=n: self._add("bags_reopened", n),
            )
        if not self._pick_done():
            return None
        # 4. after pick & stage: refill bags, pallets, cardboard
        aisles = tw.active_aisles()
        if len(self.aisles_refilled) < len(aisles):
            aisle = aisles[len(self.aisles_refilled)]
            return (
                "refill_bags",
                f"Refill bag supply — aisle {aisle}",
                c.refill_bags_minutes_per_aisle,
                lambda aisle=aisle: self.aisles_refilled.append(aisle),
            )
        room = c.pallet_trailer_capacity_stacks - self.pallet_trailer_stacks
        if self.pallet_stacks_cleared < self.pallet_stacks_total():
            return (
                "clear_pallets",
                f"Clear empty pallets ({self.pallet_stacks_cleared}/"
                f"{self.pallet_stacks_total()} stacks)"
                + (" → pallet trailer" if room > 0 else " → pallet bay (trailer full)"),
                c.pallet_stack_minutes,
                self._stack_cleared,
            )
        if self.pallet_stacks_cleared > self.pallet_stacks_loaded and room > 0:
            return (
                "clear_pallets",
                "Load pallet stacks from the bay into the pallet trailer",
                c.pallet_stack_minutes * 0.6,
                self._stack_loaded,
            )
        if (
            self.cardboard_loads_done < self.cardboard_loads_total()
            and self.compactor_loads < c.compactor_capacity_loads
        ):
            return (
                "cardboard",
                f"Cardboard to the compactor ({self.cardboard_loads_done}/"
                f"{self.cardboard_loads_total()} loads)",
                c.cardboard_load_minutes,
                self._cardboard_load,
            )
        return None

    def _add(self, attr: str, n: int) -> None:
        setattr(self, attr, getattr(self, attr) + n)

    def _phase_done(self, tr: dict, g: dict, ph: dict) -> None:
        ph["status"], ph["done_clock"] = "done", _clock(self.env.now / 60)
        ph["by"] = self.by if self.ended else self.associate["login"]
        if all(p["status"] == "done" for p in g["phases"]):
            self.co.phases_complete(g)
            flow = "outbound" if g["direction"].startswith("outbound") else "inbound"
            if flow == "inbound":
                tr["status"] = "docked"
            else:
                tr["status"] = "departed"
                tr["departed_clock"] = _clock(self.env.now / 60)
        self.log.append(
            {"clock": _clock(self.env.now / 60), "what": f"{g['gtdr_id']} {ph['phase']} phase done"}
        )

    def _unloaded(self, tr: dict, n: float) -> None:
        tr["unloaded"] = min(tr["units"], tr["unloaded"] + int(round(n)))
        if tr["unloaded"] >= tr["units"]:
            t = self.co.trips[tr["trip_index"]]
            t["on_floor"] = tr["units"]
            self.tw.log(
                "inbound", f"Tomorrow's {tr['trip_id']} unloaded — {tr['units']:,} on the floor"
            )
            self._leave(tr)

    def _leave(self, tr: dict) -> None:
        tr["status"] = "ready_to_leave"
        self._gtdr(tr, "outbound")

    def _stack_cleared(self) -> None:
        self.pallet_stacks_cleared += 1
        if self.pallet_trailer_stacks < self.c.pallet_trailer_capacity_stacks:
            self._stack_loaded()

    def _stack_loaded(self) -> None:
        self.pallet_stacks_loaded += 1
        self.pallet_trailer_stacks += 1

    def _pallet_swapped(self, tr: dict) -> None:
        """The carrier takes the loaded pallet trailer and leaves the empty one."""
        tr["units"] = self.pallet_trailer_stacks * self.c.pallets_per_stack
        tr["stacks_out"] = self.pallet_trailer_stacks
        self.pallet_stacks_shipped += self.pallet_trailer_stacks
        self.pallet_trailer_stacks = 0
        self._leave(tr)

    def _skip_swapped(self, tr: dict) -> None:
        self.compactor_loads = 0
        self._leave(tr)

    def _cardboard_load(self) -> None:
        self.cardboard_loads_done += 1
        self.compactor_loads += 1

    # --- work sources --------------------------------------------------------------------

    def _pick_done(self) -> bool:
        tw = self.tw
        return tw.pick_started and all(r.picked_at is not None or r.sidelined for r in tw.routes)

    def bag_locations_emptied(self) -> int:
        return sum(r.bags for r in self.tw.routes if r.picked_at is not None)

    def pallet_stacks_total(self) -> int:
        tw, c = self.tw, self.c
        pallets = sum(
            math.ceil(plan.volume / c.units_per_pallet)
            for plan, trip in zip(tw.config.linehauls, tw.trips, strict=False)
            if trip.arrived_at is not None
        )
        return math.ceil(pallets / c.pallets_per_stack)

    def cardboard_loads_total(self) -> int:
        return math.ceil(self.tw.counters["inducted"] / self.c.units_per_cardboard_load)

    def on_floor_for_tomorrow(self) -> int:
        return sum(tr["unloaded"] for tr in self.trucks if tr["type"] == "next_day_linehaul")

    def _handover(self) -> list[str]:
        out = []
        emptied = self.bag_locations_emptied()
        if self.bags_reopened < emptied:
            out.append(f"{emptied - self.bags_reopened} bag location(s) still to open")
        aisles = self.tw.active_aisles()
        if len(self.aisles_refilled) < len(aisles):
            out.append(f"{len(aisles) - len(self.aisles_refilled)} aisle(s) need bags refilled")
        left = self.pallet_stacks_total() - self.pallet_stacks_cleared
        if left > 0:
            out.append(f"{left} pallet stack(s) still on the floor")
        cb = self.cardboard_loads_total() - self.cardboard_loads_done
        if cb > 0:
            out.append(
                f"{cb} cardboard load(s) left"
                + (
                    " (compactor full — skip not swapped)"
                    if self.compactor_loads >= self.c.compactor_capacity_loads
                    else ""
                )
            )
        for tr in self.trucks:
            name = tr.get("trip_id") or tr["trailer"]
            if tr["status"] in ("in_yard", "docked", "ready_to_leave"):
                out.append(f"{name} still on site ({tr['status'].replace('_', ' ')})")
            if tr["type"] == "next_day_linehaul" and 0 < tr["unloaded"] < tr["units"]:
                out.append(f"{name}: {tr['units'] - tr['unloaded']:,} parcels still on the trailer")
        return out

    # --- view ----------------------------------------------------------------------------------

    def view(self) -> dict:
        now = self.env.now / 60
        emptied = self.bag_locations_emptied()
        aisles = self.tw.active_aisles()
        a = self.associate
        chores = [
            {
                "key": "reopen_bag_locations",
                "label": "Open new bags in locations emptied by pick & stage",
                "done": self.bags_reopened,
                "total": emptied,
                "when": "during pick & stage",
            },
            {
                "key": "refill_bags",
                "label": "Refill bag supply per aisle",
                "done": len(self.aisles_refilled),
                "total": len(aisles),
                "when": "after pick & stage",
            },
            {
                "key": "clear_pallets",
                "label": "Clear empty pallets (stacks)",
                "done": self.pallet_stacks_cleared,
                "total": self.pallet_stacks_total(),
                "when": "after pick & stage",
            },
            {
                "key": "load_pallet_trailer",
                "label": "Pallet stacks loaded into the pallet trailer",
                "done": self.pallet_stacks_loaded,
                "total": self.pallet_stacks_cleared,
                "when": "as pallets are cleared (bay when the trailer is full)",
            },
            {
                "key": "cardboard",
                "label": "Cardboard loads into the compactor",
                "done": self.cardboard_loads_done,
                "total": self.cardboard_loads_total(),
                "when": "after pick & stage",
            },
        ]
        trucks = []
        for tr in self.trucks:
            row = {k: v for k, v in tr.items() if k != "trip_index"}
            row["gtdr_records"] = [self.co.gtdr_by_id(g) for g in tr["gtdr"]]
            trucks.append(row)
        return {
            "now_clock": _clock(now),
            "on_site": self.on_site(now),
            "leaders": [
                {k: v for k, v in s.items() if k not in ("start_minute", "end_minute")}
                for s in self.leaders
            ],
            "associate": {
                **a,
                "shift": f"{_clock(self.c.associate_start_minute)}–"
                f"{_clock(self.c.associate_end_minute)}",
                "utilisation": round(
                    a["busy_minutes"]
                    / max(
                        1.0, min(now, self.c.associate_end_minute) - self.c.associate_start_minute
                    ),
                    2,
                )
                if now > self.c.associate_start_minute
                else None,
            },
            "trucks": trucks,
            "truck_types": TRUCK_TYPES,
            "chores": chores,
            "compactor": {
                "loads": self.compactor_loads,
                "capacity": self.c.compactor_capacity_loads,
                "full": self.compactor_loads >= self.c.compactor_capacity_loads,
            },
            "pallet_trailer": {
                "stacks": self.pallet_trailer_stacks,
                "capacity": self.c.pallet_trailer_capacity_stacks,
                "shipped_stacks": self.pallet_stacks_shipped,
                "at_bay": self.pallet_stacks_cleared - self.pallet_stacks_loaded,
            },
            "on_floor_for_tomorrow": self.on_floor_for_tomorrow(),
            # handed over once the associate is off shift; until then it is
            # the work still outstanding (none before the PM associate starts)
            "handover": self.handover if self.ended else [],
            "outstanding": self._handover()
            if now >= self.c.associate_start_minute and not self.ended
            else [],
            "ended": self.ended,
            "log": self.log[-30:],
            "gtdr_rule": "Arriving: outside phase, then inside phase. Leaving: inside phase, "
            "then outside phase. Checklist items are generic (public yard-safety guidance) — "
            "replace with the site's GTDR procedure.",
            "simulated": True,
        }
