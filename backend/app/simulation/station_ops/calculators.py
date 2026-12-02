"""Station calculators (v2.3): the supervisor spreadsheets, inside StationOS.

Three calculators supervisors keep in spreadsheets today, as pure functions
(testable, no twin needed) plus defaults pre-filled from the live day:

1. **TPH & sortation headcount** — volume, task rates and the sort window
   give the headcount each task needs; the staff-hours table gives total
   hours, TPH and SPH, and the hours to bridge to a TPH target.
2. **Pick & stage headcount** — routes × route cycle time ÷ pick window
   gives pick heads; add fixed roles (traffic controllers) for the total;
   compare with who is on site → VET needed or VTO possible.
3. **Pick & stage progress** — per wave: staging heads × minutes left
   (capacity) against pick lists left × route cycle time (work). Negative
   difference = the wave is at risk, and by how many routes.

Provenance:
- *observed* (reproduced from the owner's calculator sheets and checked
  against their numbers): TPH = volume ÷ total hours; SPH = volume ÷ direct
  associate hours; hours to bridge = volume ÷ target TPH − total hours;
  task HC = volume share ÷ (rate × window); pick heads = routes × RCT ÷
  minutes; progress difference = HC × minutes left − lists × RCT.
- *proposed*: every default rate, share, window and target (editable), the
  VET/VTO wording of the on-site gap, and the per-wave pre-fill.
Nothing here is a validated org metric (OPEN_QUESTIONS Q27–Q29).
"""

from __future__ import annotations

import math
from typing import TYPE_CHECKING, Literal

from pydantic import BaseModel, Field

if TYPE_CHECKING:  # pragma: no cover
    from app.simulation.station_ops.model import StationOpsTwin

Share = Literal["all", "automated", "manual"]


# --- 1. TPH & sortation headcount ------------------------------------------------------------


class TaskRate(BaseModel):
    task: str = Field(max_length=40)
    rate: float = Field(gt=0, le=20000, description="units per hour per person")
    share: Share = "all"


class StaffRow(BaseModel):
    group: str = Field(max_length=40)
    staff: float = Field(ge=0, le=500)
    hours_each: float = Field(ge=0, le=14)
    #: Direct associate hours count towards SPH (supervisors/support don't).
    direct: bool = True


class TphIn(BaseModel):
    volume: float = Field(gt=0, le=500000)
    sort_window_hours: float = Field(gt=0, le=16)
    automated_share: float = Field(0.0, ge=0, le=1)
    tasks: list[TaskRate] = Field(min_length=1, max_length=20)
    staff: list[StaffRow] = Field(min_length=1, max_length=20)
    #: Extra hours from VET (+) or hours released by VTO (−).
    vet_vto_hours: float = Field(0.0, ge=-500, le=500)
    targets: dict[str, float] = Field(default_factory=dict, max_length=6)


def tph_calc(inp: TphIn) -> dict:
    share = {
        "all": 1.0,
        "automated": inp.automated_share,
        "manual": 1.0 - inp.automated_share,
    }
    tasks = []
    for t in inp.tasks:
        vol = inp.volume * share[t.share]
        hc = vol / (t.rate * inp.sort_window_hours)
        tasks.append(
            {
                "task": t.task,
                "rate": t.rate,
                "share": t.share,
                "volume": round(vol),
                "hc": round(hc, 2),
                "hc_required": math.ceil(hc - 1e-9) if hc > 0 else 0,
            }
        )
    sort_hc = sum(t["hc_required"] for t in tasks)
    staff = [{**s.model_dump(), "hours": round(s.staff * s.hours_each, 2)} for s in inp.staff]
    total_hours = sum(s["hours"] for s in staff) + inp.vet_vto_hours
    direct_hours = sum(s["hours"] for s in staff if s["direct"]) + inp.vet_vto_hours
    tph = inp.volume / total_hours if total_hours > 0 else None
    sph = inp.volume / direct_hours if direct_hours > 0 else None
    targets = []
    for name, target in inp.targets.items():
        if target <= 0:
            continue
        bridge = inp.volume / target - total_hours
        targets.append(
            {
                "name": name,
                "tph": target,
                "hours_to_bridge": round(bridge, 2),
                "meaning": (
                    f"{bridge:.1f} h of room before TPH falls to {target:g}"
                    if bridge >= 0
                    else f"cut {-bridge:.1f} h to reach {target:g} TPH"
                ),
                "met": tph is not None and tph >= target,
            }
        )
    return {
        "tasks": tasks,
        "sort_hc_required": sort_hc,
        "staff": staff,
        "vet_vto_hours": inp.vet_vto_hours,
        "total_hours": round(total_hours, 2),
        "direct_hours": round(direct_hours, 2),
        "tph": round(tph, 2) if tph else None,
        "sph": round(sph, 2) if sph else None,
        "targets": targets,
        "formulas": {
            "task_hc": "volume × share ÷ (rate × sort window)",
            "tph": "volume ÷ total hours (all staff + VET − VTO)",
            "sph": "volume ÷ direct associate hours",
            "hours_to_bridge": "volume ÷ target TPH − total hours",
        },
        "provenance": "observed formulas (owner's calculator); proposed defaults",
    }


# --- 2. pick & stage headcount -----------------------------------------------------------------


class PickHcIn(BaseModel):
    volume: float = Field(gt=0, le=500000)
    routes: int = Field(gt=0, le=2000)
    rct_minutes: float = Field(gt=0, le=120, description="route cycle time: pick + stage one route")
    pick_window_minutes: float = Field(gt=0, le=600)
    traffic_controllers: int = Field(0, ge=0, le=100)
    on_site: int | None = Field(None, ge=0, le=1000)


def pick_hc_calc(inp: PickHcIn) -> dict:
    heads = inp.routes * inp.rct_minutes / inp.pick_window_minutes
    total = math.ceil(heads - 1e-9) + inp.traffic_controllers
    out = {
        "spr": round(inp.volume / inp.routes, 1),
        "pick_heads": round(heads, 2),
        "pick_heads_required": math.ceil(heads - 1e-9),
        "traffic_controllers": inp.traffic_controllers,
        "total_heads_required": total,
        "on_site": inp.on_site,
        "gap": None,
        "advice": None,
        "formulas": {
            "pick_heads": "routes × route cycle time ÷ pick window minutes",
            "total": "⌈pick heads⌉ + traffic controllers",
            "gap": "on site − total required (+ = VTO possible, − = VET needed)",
        },
        "provenance": "observed formula (owner's calculator); proposed VET/VTO wording",
    }
    if inp.on_site is not None:
        gap = inp.on_site - total
        out["gap"] = gap
        out["advice"] = (
            f"VTO could be offered to {gap}"
            if gap > 0
            else f"VET needed for {-gap}"
            if gap < 0
            else "Exactly staffed"
        )
    return out


# --- 3. pick & stage progress ------------------------------------------------------------------


class ProgressIn(BaseModel):
    staging_hc: float = Field(ge=0, le=500)
    minutes_remaining: float = Field(ge=0, le=600)
    pick_lists: int = Field(ge=0, le=2000)
    rct_minutes: float = Field(gt=0, le=120)


def progress_calc(inp: ProgressIn) -> dict:
    capacity = inp.staging_hc * inp.minutes_remaining
    required = inp.pick_lists * inp.rct_minutes
    diff = capacity - required
    at_risk = diff < 0
    return {
        "capacity_minutes": round(capacity, 1),
        "required_minutes": round(required, 1),
        "difference_minutes": round(diff, 1),
        "at_risk": at_risk,
        "routes_at_risk": math.ceil(-diff / inp.rct_minutes - 1e-9) if at_risk else 0,
        "routes_ahead": round(diff / inp.rct_minutes, 1) if not at_risk else 0.0,
        "heads_needed": math.ceil(required / inp.minutes_remaining - 1e-9)
        if inp.minutes_remaining > 0
        else None,
        "formulas": {
            "capacity": "staging heads × minutes remaining",
            "required": "pick lists remaining × route cycle time",
            "difference": "capacity − required (negative = at risk)",
            "routes_at_risk": "⌈−difference ÷ route cycle time⌉",
            "heads_needed": "⌈required ÷ minutes remaining⌉",
        },
        "provenance": "observed formula (owner's calculator)",
    }


# --- defaults from the live day ------------------------------------------------------------------


def _observed_rct(tw: StationOpsTwin) -> float | None:
    """Average minutes one picker spends to pick and stage a route today."""
    xs = [
        (r.staged_at - r.pick_started_at) / 60
        for r in tw.routes
        if r.staged_at is not None and r.pick_started_at is not None
    ]
    return round(sum(xs) / len(xs), 1) if len(xs) >= 3 else None


def defaults(tw: StationOpsTwin) -> dict:
    """Pre-filled inputs for all three calculators (every value editable)."""
    c = tw.config
    vol = float(len(tw.pkgs) or c.planned_volume)
    sort_end = c.cycle.pick_start_minute - c.cycle.sequencing_minutes
    window = max(1.0, (sort_end - c.induct.start_minute) / 60)
    ic = c.induct
    auto_share = 0.0
    if ic.automated_lines:
        auto_cap = ic.automated_lines * ic.automated_rate_pph
        manual_cap = max(0, ic.lines - ic.automated_lines) * ic.rate_pph_per_line
        auto_share = round(min(ic.conveyable_share, auto_cap / max(1.0, auto_cap + manual_cap)), 2)
    present = [a for a in tw.assocs if a.present]
    sort_staff = sum(1 for a in present if a.home_role != "pick" and not a.vet)
    pick_staff = sum(1 for a in present if a.home_role == "pick" and not a.vet)
    vet = sum(1 for a in present if a.vet)
    tph = {
        "volume": vol,
        "sort_window_hours": round(window, 2),
        "automated_share": auto_share,
        "tasks": [
            {"task": "Loader", "rate": float(ic.rate_pph_per_line), "share": "all"},
            {"task": "Inductor / labeller", "rate": float(ic.rate_pph_per_line), "share": "all"},
            {"task": "Water spider", "rate": 2200.0, "share": "all"},
            {"task": "Problem solve", "rate": 3000.0, "share": "all"},
            {"task": "Manual stow", "rate": float(c.stow.rate_pph_per_stower), "share": "manual"},
            {
                "task": "Automated-line stow",
                "rate": float(c.stow.rate_pph_per_stower) * 0.9,
                "share": "automated",
            },
        ],
        "staff": [
            {"group": "Sort associates", "staff": sort_staff, "hours_each": 10, "direct": True},
            {"group": "Sort supervisors", "staff": 2, "hours_each": 10, "direct": False},
            {
                "group": "Pick & stage associates",
                "staff": pick_staff,
                "hours_each": 4,
                "direct": True,
            },
            {"group": "Pick & stage supervisors", "staff": 1, "hours_each": 6, "direct": False},
            {"group": "Support (quality, stores)", "staff": 1, "hours_each": 8, "direct": False},
        ],
        "vet_vto_hours": float(vet * 4),
        "targets": {"Last week": 60.0, "Goal": 72.0},
    }
    routes = len(tw.routes)
    rct = _observed_rct(tw) or 13.0
    waves = c.outbound.wave_stage_by_minutes
    pick_window = max(30.0, (max(waves) if waves else tw.cutoff / 60 + 120) - tw.cutoff / 60)
    pick = {
        "volume": vol,
        "routes": routes,
        "rct_minutes": rct,
        "pick_window_minutes": round(pick_window),
        "traffic_controllers": max(1, round(routes / 15)),
        "on_site": expected_pickers(tw),
    }
    return {
        "tph": tph,
        "pick_hc": pick,
        "progress": waves_progress(tw, rct),
        "rct_observed": _observed_rct(tw) is not None,
        "note": "Pre-filled from the live (simulated) day; every value can be edited. Default "
        "rates, shares, hours and targets are proposed.",
    }


_TO_PICK = ("induct", "nc_induct", "stow", "nc_stow", "pick")


def expected_pickers(tw: StationOpsTwin) -> int:
    """People picking: once pick starts, the pickers on the floor; before it,
    everyone who will move to pick (inductors and stowers move to pick &
    stage when sort is done, plus the dedicated pickers)."""
    if tw.now_minute >= tw.cutoff / 60:
        return sum(1 for a in tw.assocs if a.present and a.role == "pick" and a.task != "off_shift")
    return sum(1 for a in tw.assocs if a.present and a.role in _TO_PICK)


def waves_progress(tw: StationOpsTwin, rct: float | None = None) -> list[dict]:
    """Each wave's progress check, pre-filled from the live day: pickers on the
    floor work the earliest waves first, so wave k's work is every route in
    waves ≤ k not yet staged, against the minutes left to wave k's stage-by."""
    rct = rct or _observed_rct(tw) or 13.0
    now = tw.now_minute
    pick_start = tw.cutoff / 60
    hc = expected_pickers(tw)
    out = []
    remaining = 0
    for w in sorted({r.wave for r in tw.routes}):
        routes = [r for r in tw.routes if r.wave == w and not r.sidelined]
        if not routes:
            continue
        stage_by = min(r.stage_by for r in routes) / 60  # seconds → minutes
        left = [
            r
            for r in routes
            if r.staged_at is None and r.status not in ("staged", "loading", "departed")
        ]
        remaining += len(left)
        start = max(now, pick_start)
        minutes = max(0.0, stage_by - start)
        res = progress_calc(
            ProgressIn(
                staging_hc=hc, minutes_remaining=minutes, pick_lists=remaining, rct_minutes=rct
            )
        )
        out.append(
            {
                "wave": w,
                "stage_by_minute": round(stage_by, 1),
                "routes": len(routes),
                "routes_left_in_wave": len(left),
                "inputs": {
                    "staging_hc": hc,
                    "minutes_remaining": round(minutes, 1),
                    "pick_lists": remaining,
                    "rct_minutes": rct,
                },
                **res,
                "done": not left,
            }
        )
    return out
