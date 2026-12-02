"""Who does what: the action policy (v2.3, ADR-0009 amendment 2026-12-01).

StationOS keeps a *digital record* of a station. Most of what moves a
metric — stow WIP, induct rate, pick progress — is people doing physical
work on the floor. A button in StationOS cannot make a loader load more
smalls or a stower walk to another aisle. So every action belongs to
exactly one class:

- ``auto``   — the agents do it on their own, in every mode, because
  nothing is lost if it is wrong: driver / DSP messages and StationOS's own
  data upkeep (the hourly truckfile refresh, the linehaul watch list).
  Always logged and shown.
- ``system`` — a change to a station system (a plan, a cycle, a route, a
  VET/VTO offer, the rotation). It needs a person's approval; once
  approved it *is* the change, so the record updates immediately.
- ``floor``  — a physical change people must make on the floor (move or
  swap associates, slow the loaders, open a spare line, sweep an aisle).
  Approving it only issues an *instruction*. The record changes when a
  supervisor marks it **done on the floor** — and then StationOS checks
  whether the expected effect actually shows up in the data. With live
  data, the data itself is the proof; nothing is applied by a button.

The steps and checks below are proposed wording, not a documented SOP.
"""

from __future__ import annotations

from typing import Literal

ActionClass = Literal["auto", "system", "floor"]

#: Simulated time between "approved" and "done on the floor" when the twin
#: runs on autopilot (people walk, brief, swap) — proposed. The per-kind lag
#: (floor_lag) is 0 where the twin already models the physical time itself
#: (restaging sends the nearest associate with a walk time; a sweep or a yard
#: marshal takes a real associate off their task); this is the longest one.
FLOOR_LAG_MINUTES = 6.0
_LAG: dict[str, float] = {
    "move_associates": 5.0,
    "swap_associates": 5.0,
    "open_induct_line": 6.0,
    "induct_mix": 2.0,
    "pace_induct": 2.0,
    "pause_belt": 1.0,
    "force_induct": 0.0,
    "priority_late_linehauls": 3.0,
    "resequence_unload": 3.0,
    "restage_cart": 0.0,
    "direct_sweep": 0.0,
    "add_yard_marshal": 0.0,
    "rebalance_finger": 2.0,
    "start_scrub": 0.0,
    "search_bags": 4.0,
}


def floor_lag(kind: str) -> float:
    """Minutes from instruction to the change on the floor (proposed)."""
    return _LAG.get(kind, FLOOR_LAG_MINUTES) if is_floor(kind) else 0.0


#: How long after "done on the floor" StationOS waits before checking that
#: the change shows in the data — proposed.
VERIFY_AFTER_MINUTES = 15.0

# kind → (class, owning system, plain description, physical steps for floor actions)
_P: dict[str, tuple[ActionClass, str, str, str | None]] = {
    # --- auto: nothing is lost if it is wrong ---------------------------------------------
    "notify_drivers": ("auto", "Driver & DSP system", "Message drivers / DSPs", None),
    "notify_swipe_finish": ("auto", "Driver & DSP system", "Remind a driver to swipe", None),
    "refresh_truckfile": ("auto", "StationOS", "Hourly truckfile refresh", None),
    "watch_trip": ("auto", "StationOS", "Add a linehaul to the watch list", None),
    # --- system: a change to a plan or a system, needs approval -----------------------------
    "add_stowers": ("system", "Labour (VET)", "Call in VET stowers", None),
    "add_pickers": ("system", "Labour (VET)", "Call in VET pickers", None),
    "offer_vet": ("system", "Labour (VET)", "Offer VET", None),
    "offer_vto": ("system", "Labour (VTO)", "Offer VTO", None),
    "post_opportunity": ("system", "Labour (VET/VTO)", "Post a VET/VTO opportunity", None),
    "close_window": ("system", "Labour (VET/VTO)", "Close a VET/VTO window", None),
    "extend_cutoff": ("system", "Command center", "Move induct end / pick start", None),
    "change_cycle": ("system", "Command center", "Move late volume to the next cycle", None),
    "enable_cycle": ("system", "Command center", "Enable the next cycle", None),
    "prioritize_route": ("system", "Command center", "Prioritise a route for pick", None),
    "sideline_route": ("system", "Command center", "Sideline a route", None),
    "unsideline_route": ("system", "Command center", "Bring a sidelined route back", None),
    "move_route_wave": ("system", "Driver & DSP system", "Move a route to a later wave", None),
    "reassign_standby": ("system", "Driver & DSP system", "Send a standby driver", None),
    "request_replacement_van": ("system", "Driver & DSP system", "Request a replacement van", None),
    "approve_damaged": ("system", "Command center", "Approve damaged packages", None),
    "check_ferry": ("system", "Linehaul system", "Check ferry status", None),
    "draft_gtdr": ("system", "Linehaul system", "Draft GTDRs", None),
    "replan_next_day": ("system", "Shift plan", "Re-plan tomorrow", None),
    "rerun_rotation": ("system", "Shift plan", "Re-run the shift rotation", None),
    "approve_plan": ("system", "Shift plan", "Approve tomorrow's shift plan", None),
    # --- floor: people must physically do it -------------------------------------------------
    "move_associates": (
        "floor",
        "Floor",
        "Move associates to another task",
        "Walk to the named associate(s), brief them and send them to the new task; "
        "update their task in the labour tool.",
    ),
    "swap_associates": (
        "floor",
        "Floor",
        "Swap two associates",
        "Bring the faster associate to the belt, send the slower one to their task; "
        "both badge into the new task.",
    ),
    "open_induct_line": (
        "floor",
        "Floor",
        "Open a spare induct line",
        "Power up the spare belt, clear it, move the named associate onto it and load "
        "the first container.",
    ),
    "induct_mix": (
        "floor",
        "Floor",
        "Change what the loaders load",
        "Tell the loaders on every belt which mix to load (more smalls, or back to "
        "the regular mix).",
    ),
    "pace_induct": (
        "floor",
        "Floor",
        "Change the loaders' pace",
        "Tell the loaders to slow down until stowers catch up (or back to normal pace).",
    ),
    "pause_belt": (
        "floor",
        "Floor",
        "Stop a belt",
        "Stop the named belt, keep its loader on standby, restart when told.",
    ),
    "force_induct": (
        "floor",
        "Floor",
        "Keep inducting past induct end",
        "Keep the inductors on the belts and induct the late trailer before sequencing.",
    ),
    "priority_late_linehauls": (
        "floor",
        "Yard & dock",
        "Unload late linehauls first",
        "Yard marshal moves the late trailers to the next free doors; dock team "
        "unloads them first.",
    ),
    "resequence_unload": (
        "floor",
        "Yard & dock",
        "Change the unload order",
        "Yard marshal moves the named trailer to the next free door.",
    ),
    "restage_cart": (
        "floor",
        "Floor",
        "Re-stage a cart",
        "Move the cart to its correct staging lane and re-scan it.",
    ),
    "direct_sweep": (
        "floor",
        "Floor",
        "Sweep an aisle",
        "Send a problem-solver to sweep the named aisle for left-behind packages.",
    ),
    "add_yard_marshal": (
        "floor",
        "Yard & dock",
        "Add a yard marshal",
        "Send an associate to the yard to help with van checks.",
    ),
    "rebalance_finger": (
        "floor",
        "Floor",
        "Rebalance a finger",
        "Move stowers / buffer space onto the full finger.",
    ),
    "start_scrub": (
        "floor",
        "Floor",
        "Run a scrub",
        "Walk the floor (or reconcile returns) and record what was found.",
    ),
    "search_bags": (
        "floor",
        "Floor",
        "Search bags for a missing parcel",
        "Search the named bags in order (most likely first) for the missing parcel; "
        "if found, scan it and stow it to its own bag.",
    ),
    # injected by scenarios / the demo, never by a person or an agent
    "inject_disruption": ("system", "Simulation", "Inject a disruption (twin only)", None),
}

#: Floor actions whose effect StationOS can check in the data afterwards:
#: kind → (metric, expected direction, plain label). Proposed checks.
VERIFY: dict[str, tuple[str, int, str]] = {
    "induct_mix": ("induct_fph", +1, "induct rate (packages / h)"),
    "swap_associates": ("induct_fph", +1, "induct rate (packages / h)"),
    "open_induct_line": ("induct_fph", +1, "induct rate (packages / h)"),
    "pace_induct": ("wip_minutes", -1, "stow WIP (minutes)"),
    "pause_belt": ("wip_minutes", -1, "stow WIP (minutes)"),
    "move_associates": ("stow_fph", +1, "stow rate (packages / h)"),
}


def action_class(kind: str) -> ActionClass:
    return _P.get(kind, ("system", "", "", None))[0]


def is_floor(kind: str) -> bool:
    return action_class(kind) == "floor"


def is_auto(kind: str) -> bool:
    return action_class(kind) == "auto"


def describe(kind: str) -> dict:
    cls, system, label, steps = _P.get(kind, ("system", "", kind.replace("_", " "), None))
    out = {
        "kind": kind,
        "class": cls,
        "system": system,
        "label": label,
        "needs_approval": cls != "auto",
        "steps": steps,
        "verify": None,
    }
    if kind in VERIFY:
        metric, direction, what = VERIFY[kind]
        out["verify"] = {"metric": metric, "direction": direction, "label": what}
    return out


def verify_spec(kind: str, target: str | None, params: dict) -> tuple[str, int, str] | None:
    """What to check after a floor action — only where the direction is clear."""
    if kind == "induct_mix" and (target or "smalls") != "smalls":
        return None
    if kind == "pace_induct" and (target or "slow") != "slow":
        return None
    if kind == "move_associates":
        to = target or params.get("to_role")
        if to != "stow":
            return None
    return VERIFY.get(kind)


def table() -> list[dict]:
    """The whole policy, for the UI legend and the API."""
    order = {"auto": 0, "system": 1, "floor": 2}
    rows = [describe(k) for k in _P if k != "inject_disruption"]
    return sorted(rows, key=lambda r: (order[r["class"]], r["system"], r["label"]))


#: Driver / DSP messages and StationOS's own data upkeep: done without approval.
AUTO_KINDS: frozenset[str] = frozenset(k for k, v in _P.items() if v[0] == "auto")
FLOOR_KINDS: frozenset[str] = frozenset(k for k, v in _P.items() if v[0] == "floor")
