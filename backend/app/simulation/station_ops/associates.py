"""Associate performance across shifts (v2.3).

Three things a supervisor needs when deploying people:
- **history** — each associate's rate per task over their previous shifts;
- **this shift** — what they have done today, task by task (from the twin);
- **status today** — on the floor, absent, VTO accepted, VET (extra hours).

History is synthetic and display-only: it is derived from a hash of the
associate's login (like trip details, never from the twin's RNG streams),
centred on the same underlying skill the twin uses, so "faster in previous
shifts" agrees with how fast they actually work in the simulation.

Governance: individual performance supports *deployment suggestions and
coaching* only. A person decides every move; it is never used for automated
ranking, discipline or pay. Per-associate rows are for the manager role
(claimed, not authenticated — see OPEN_QUESTIONS).
"""

from __future__ import annotations

import hashlib
import random
from typing import TYPE_CHECKING

if TYPE_CHECKING:  # pragma: no cover
    from app.simulation.station_ops.model import StationOpsTwin

#: Tasks tracked in the history, and the twin roles that feed them.
TASKS = ("induct", "stow", "pick", "problem_solve")
TASK_LABEL = {
    "induct": "Induct / load",
    "stow": "Stow",
    "pick": "Pick & stage",
    "problem_solve": "Problem solve",
}
HISTORY_SHIFTS = 10
#: twin role → tracked task key
_TASK_OF = {
    "induct": "induct",
    "nc_induct": "induct",
    "stow": "stow",
    "nc_stow": "stow",
    "pick": "pick",
    "problem_solve": "problem_solve",
    "high_value": "problem_solve",
}
#: Minimum time on a task this shift before its rate is shown (proposed).
MIN_HOURS_FOR_RATE = 0.25
#: A replacement must have loaded at least this much faster to be suggested.
SWAP_MIN_GAIN = 0.12


def _rng(*keys) -> random.Random:
    h = hashlib.sha256(":".join(map(str, keys)).encode()).hexdigest()
    return random.Random(int(h[:16], 16))


def base_rate(tw: StationOpsTwin, task: str) -> float:
    """Typical units per hour for a task (from the station's config; pick and
    problem-solve rates are proposed)."""
    c = tw.config
    return {
        "induct": float(c.induct.rate_pph_per_line),
        "stow": float(c.stow.rate_pph_per_stower),
        "pick": 260.0,
        "problem_solve": 45.0,
    }[task]


def history(tw: StationOpsTwin, a) -> list[dict]:
    """The associate's last shifts (most recent first): task, hours, rate."""
    r = _rng("assoc-history", tw.config.seed, a.login)
    home = {"nc_induct": "induct", "nc_stow": "stow", "high_value": "problem_solve"}.get(
        a.home_role, a.home_role
    )
    home = home if home in TASKS else "stow"
    others = [t for t in TASKS if t != home]
    second = r.choice(others)
    shifts = []
    n = r.randint(4, HISTORY_SHIFTS) if not a.vet else r.randint(1, 4)
    for k in range(n):
        u = r.random()
        task = home if u < 0.6 else second if u < 0.85 else r.choice(others)
        hours = round(r.uniform(6.5, 9.0), 1)
        rate = base_rate(tw, task) * a.skill * r.uniform(0.88, 1.12)
        shifts.append(
            {
                "shift": k + 1,
                "days_ago": k + 1 + k // 5 * 2,
                "task": task,
                "task_label": TASK_LABEL[task],
                "hours": hours,
                "uph": round(rate),
                "units": round(rate * hours),
            }
        )
    return shifts


def history_by_task(tw: StationOpsTwin, a) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for s in history(tw, a):
        d = out.setdefault(s["task"], {"shifts": 0, "hours": 0.0, "units": 0})
        d["shifts"] += 1
        d["hours"] += s["hours"]
        d["units"] += s["units"]
    for d in out.values():
        d["uph"] = round(d["units"] / d["hours"]) if d["hours"] else None
        d["hours"] = round(d["hours"], 1)
    return out


def _hours_in(a, roles: tuple[str, ...], now_min: float) -> float:
    """Hours in `roles` this shift. The last task ends when the associate's
    shift did (their last activity), not "now"."""
    h = 0.0
    hist = list(a.history)
    stop = now_min
    if a.task == "off_shift" and a.last_activity is not None:
        stop = min(now_min, a.last_activity / 60)
    for k, (m, role) in enumerate(hist):
        end = hist[k + 1][0] if k + 1 < len(hist) else stop
        if role in roles:
            h += max(0.0, end - m)
    return h / 60


def this_shift(tw: StationOpsTwin) -> dict[str, dict[str, dict]]:
    """login → task → {hours, units, uph} for the current shift."""
    now_min = tw.now_minute
    units: dict[tuple[str, str], int] = {}
    for r in tw.routes:  # packages picked, credited to the route's picker
        if r.picker and r.picked_at is not None:
            units[(r.picker, "pick")] = units.get((r.picker, "pick"), 0) + len(r.packages)
    for p in tw.pkgs:
        if p.inducted_by:
            units[(p.inducted_by, "induct")] = units.get((p.inducted_by, "induct"), 0) + 1
        if p.stowed_by:
            units[(p.stowed_by, "stow")] = units.get((p.stowed_by, "stow"), 0) + 1
    roles = {
        "induct": ("induct", "nc_induct"),
        "stow": ("stow", "nc_stow"),
        "pick": ("pick",),
        "problem_solve": ("problem_solve", "high_value"),
    }
    out: dict[str, dict[str, dict]] = {}
    for a in tw.assocs:
        if not a.present:
            continue
        row: dict[str, dict] = {}
        for task, rs in roles.items():
            h = _hours_in(a, rs, now_min)
            if h <= 0:
                continue
            u = units.get((a.login, task))
            if u is None:
                u = a.units if task == "problem_solve" and a.home_role in rs else 0
            row[task] = {
                "hours": round(h, 2),
                "units": u,
                "uph": round(u / h) if h >= MIN_HOURS_FOR_RATE and u else None,
            }
        out[a.login] = row
    return out


def status_today(tw: StationOpsTwin, a) -> str:
    """On floor / absent / VTO accepted / VET. A scheduled associate who isn't
    in is split into "absent" and "VTO accepted" by a display hash (the twin
    only knows they are not on the floor)."""
    if a.vet:
        return "vet"
    if a.present:
        return "on_floor" if a.task != "off_shift" or a.shift_start > tw.env.now else "off_shift"
    return "vto" if _rng("vto", tw.config.seed, a.login).random() < 0.35 else "absent"


_STATUS_LABEL = {
    "on_floor": "On the floor",
    "off_shift": "Shift ended",
    "vet": "VET accepted (extra hours)",
    "vto": "VTO accepted (off today)",
    "absent": "Absent",
}


def view(tw: StationOpsTwin) -> dict:
    today = this_shift(tw)
    rows = []
    station: dict[str, list[float]] = {t: [] for t in TASKS}
    for a in tw.assocs:
        hist = history_by_task(tw, a)
        st = status_today(tw, a)
        cur = today.get(a.login, {})
        for t, d in hist.items():
            if d["uph"]:
                station[t].append(d["uph"])
        best = max(hist.items(), key=lambda kv: (kv[1]["uph"] or 0) / base_rate(tw, kv[0]))
        rows.append(
            {
                "associate": a.login,
                "status": st,
                "status_label": _STATUS_LABEL[st],
                "home_task": a.home_role.replace("_", " "),
                "current_task": a.role.replace("_", " ") if a.present else None,
                # keys matching `this_shift` / `history` / `tasks[].key`
                "home_task_key": _TASK_OF.get(a.home_role),
                "current_task_key": _TASK_OF.get(a.role) if a.present else None,
                "activity": a.task if a.present else None,
                "location": a.location if a.present else None,
                "line": tw.line_name(a.line) if a.present and a.line else None,
                "this_shift": cur,
                "history": hist,
                "history_shifts": sum(d["shifts"] for d in hist.values()),
                "best_task": TASK_LABEL[best[0]],
                "vs_history": {
                    t: round(cur[t]["uph"] / hist[t]["uph"], 2)
                    for t in cur
                    if cur[t]["uph"] and t in hist and hist[t]["uph"]
                },
            }
        )
    counts = {k: sum(1 for r in rows if r["status"] == k) for k in _STATUS_LABEL}
    return {
        "rows": sorted(rows, key=lambda r: (r["status"] != "on_floor", r["associate"])),
        "status_counts": counts,
        "station_avg_uph": {t: round(sum(v) / len(v)) if v else None for t, v in station.items()},
        "tasks": [{"key": t, "label": TASK_LABEL[t]} for t in TASKS],
        "history_shifts": HISTORY_SHIFTS,
        "governance": "Deployment and coaching support only — a person decides every move. "
        "Never used for automated ranking, discipline or pay. Previous-shift history is "
        "synthetic (display-only, derived from the associate's login).",
        "provenance": "proposed",
    }


def detail(tw: StationOpsTwin, login: str) -> dict | None:
    a = tw.assoc_by_login(login)
    if a is None:
        return None
    return {
        "associate": a.login,
        "status": status_today(tw, a),
        "shifts": history(tw, a),
        "by_task": history_by_task(tw, a),
        "this_shift": this_shift(tw).get(a.login, {}),
    }


# --- deployment suggestions used by the agents -------------------------------------------


def slowest_inductor(tw: StationOpsTwin) -> dict | None:
    """The belt associate loading slowest this shift (with enough time on the
    belt to judge), with their rate today and their usual rate."""
    today = this_shift(tw)
    best = None
    for a in tw.assocs:
        if not a.present or a.role != "induct" or a.line is None or a.task == "off_shift":
            continue
        cur = today.get(a.login, {}).get("induct")
        if not cur or cur["uph"] is None:
            continue
        hist = history_by_task(tw, a).get("induct", {})
        row = {
            "login": a.login,
            "line": tw.line_name(a.line),
            "uph": cur["uph"],
            "hist_uph": hist.get("uph"),
            "skill_rate": cur["uph"],
        }
        if best is None or row["uph"] < best["uph"]:
            best = row
    return best


def best_replacement(tw: StationOpsTwin, slow: dict) -> dict | None:
    """Someone on shift, not on a belt, who loaded fastest in previous
    shifts — only if clearly faster than the slow associate today."""
    cands = []
    for a in tw.assocs:
        if not a.present or a.task == "off_shift" or a.shift_start > tw.env.now:
            continue
        if a.role not in ("stow", "problem_solve", "high_value") or a.login == slow["login"]:
            continue
        hist = history_by_task(tw, a).get("induct")
        if not hist or not hist["uph"] or hist["shifts"] < 2:
            continue
        cands.append((hist["uph"], hist["shifts"], a))
    if not cands:
        return None
    uph, shifts, a = max(cands, key=lambda x: (x[0], x[1]))
    # like for like: their usual rate against the slow associate's usual rate
    # (today's rate also reflects supply and breaks, not only the person)
    if uph < max(slow["uph"], slow["hist_uph"] or 0) * (1 + SWAP_MIN_GAIN):
        return None
    return {"login": a.login, "role": a.role, "hist_uph": uph, "shifts": shifts}


def who_moves(tw: StationOpsTwin, n: int, from_role: str) -> list[str]:
    """The associate(s) `move_associates` would move (same rule as the twin)."""
    out = []
    for a in sorted(tw.assocs, key=lambda x: x.skill):
        if len(out) >= n:
            break
        if a.present and a.role == from_role and a.task != "off_shift":
            out.append(a.login)
    return out
