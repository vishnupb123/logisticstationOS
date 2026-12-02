"""Floor instructions (v2.3): physical actions wait for the floor.

A floor action (action_policy.FLOOR_KINDS) — moving or swapping associates,
slowing the loaders, opening a spare line — is not something a button can
do. Approving one (or pressing its button on a page) *issues an
instruction*: a work item for the supervisor saying what to do physically.
The twin only changes when the instruction is marked **done on the floor**
(in the real station, the data would show it on its own). Fifteen minutes
later StationOS compares the metric the action was meant to move with its
value at the moment it was done and records whether the effect showed —
an observation, not a claim of cause.

An instruction nobody carries out expires with its work item; the twin
never changes for it.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from app.simulation.station_ops.action_policy import (
    VERIFY_AFTER_MINUTES,
    describe,
    verify_spec,
)

if TYPE_CHECKING:  # pragma: no cover
    from app.simulation.station_ops.model import Intervention, StationOpsTwin

#: Minutes a floor instruction stays open before it expires (proposed).
FLOOR_SLA_MINUTES = 30.0


class FloorTasks:
    def __init__(self, twin: StationOpsTwin):
        self.twin = twin
        self.items: list[dict] = []
        self._id = 0

    def _clock(self, minute: float) -> str:
        from app.simulation.station_ops.model import clock

        return clock(minute)

    def _metric(self, name: str) -> float:
        tw = self.twin
        if name == "induct_fph":
            return round(tw.induct_fph(), 1)
        if name == "stow_fph":
            return round(tw.stow_fph(), 1)
        if name == "wip_minutes":
            return round(min(999.0, tw.wip_minutes() or 0.0), 1)
        raise KeyError(name)

    def issue(
        self,
        iv: Intervention,
        *,
        title: str,
        requested_by: str,
        action_id: int | None = None,
        detail: str | None = None,
    ) -> dict:
        now = self.twin.env.now / 60
        self._id += 1
        pol = describe(iv.kind)
        task = {
            "id": f"FL-{self._id:03d}",
            "kind": iv.kind,
            "title": title,
            "detail": detail,
            "steps": pol["steps"],
            "where": pol["system"],
            "intervention": iv.model_dump(mode="json"),
            "requested_by": requested_by,
            "action_id": action_id,
            "status": "to_do",
            "created": round(now, 2),
            "created_clock": self._clock(now),
            "expires_at": round(now + FLOOR_SLA_MINUTES, 2),
            "done_at": None,
            "done_clock": None,
            "done_by": None,
            "effect": None,
            "verify": None,
        }
        wi = self.twin.work_items.add(
            kind="floor_action",
            title=f"Do on the floor: {title}",
            owner="supervisor",
            started_by=requested_by,
            ref=task["id"],
            sla_minutes=FLOOR_SLA_MINUTES,
            source_ref={"floor_task": task["id"]},
        )
        task["work_item"] = wi["id"]
        self.items.append(task)
        return task

    def by_id(self, task_id: str) -> dict | None:
        return next((t for t in self.items if t["id"] == task_id), None)

    def complete(self, task_id: str, who: str) -> dict:
        """Marked done on the floor: the twin now reflects the change."""
        from app.simulation.station_ops.model import Intervention

        t = self.by_id(task_id)
        if t is None:
            raise ValueError(f"no floor instruction {task_id}")
        if t["status"] != "to_do":
            raise ValueError(f"{task_id} is already {t['status']}")
        now = self.twin.env.now / 60
        iv = Intervention(**t["intervention"]).model_copy(
            update={"at_minute": now, "source": f"floor:{who}"}
        )
        spec = verify_spec(iv.kind, iv.target, iv.params)
        before = self._metric(spec[0]) if spec else None
        rec = self.twin.apply(iv)
        t.update(
            status="done",
            done_at=round(now, 2),
            done_clock=self._clock(now),
            done_by=who,
            effect=rec["effect"],
        )
        if spec and not rec["effect"].startswith("no-op"):
            t["verify"] = {
                "metric": spec[0],
                "label": spec[2],
                "direction": spec[1],
                "before": before,
                "check_at": round(now + VERIFY_AFTER_MINUTES, 2),
                "check_clock": self._clock(now + VERIFY_AFTER_MINUTES),
                "after": None,
                "result": "waiting",
            }
        wi = self.twin.work_items.by_id(t.get("work_item", ""))
        if wi:
            self.twin.work_items.resolve_item(wi, f"done on the floor by {who}")
        return t

    def complete_later(self, task_id: str, minutes: float, who: str) -> None:
        """Autopilot (twin only): the simulated floor team carries the
        instruction out after `minutes` — physical changes take time."""

        def proc():
            yield self.twin.env.timeout(max(0.0, minutes) * 60)
            t = self.by_id(task_id)
            if t and t["status"] == "to_do":
                self.complete(task_id, who)

        self.twin.env.process(proc())

    def tick(self) -> None:
        """Expire instructions nobody carried out; check effects that are due."""
        now = self.twin.env.now / 60
        for t in self.items:
            if t["status"] == "to_do" and now >= t["expires_at"]:
                t["status"] = "expired"
                continue
            v = t.get("verify")
            if v and v["result"] == "waiting" and now >= v["check_at"]:
                after = self._metric(v["metric"])
                v["after"] = after
                if v["metric"] == "wip_minutes" and max(after, v["before"]) >= 999:
                    # 999 = no stow flow (a break, the drain) — not a measurement
                    v["result"] = "inconclusive"
                    continue
                moved = (after - v["before"]) * v["direction"]
                v["result"] = "seen" if moved > 0 else "not_seen"

    def open_items(self) -> list[dict]:
        return [t for t in self.items if t["status"] == "to_do"]

    def view(self) -> dict:
        items = self.items[-60:]
        return {
            "items": list(reversed(items)),
            "summary": {
                "to_do": sum(1 for t in self.items if t["status"] == "to_do"),
                "done": sum(1 for t in self.items if t["status"] == "done"),
                "expired": sum(1 for t in self.items if t["status"] == "expired"),
                "effect_seen": sum(
                    1 for t in self.items if (t.get("verify") or {}).get("result") == "seen"
                ),
                "effect_not_seen": sum(
                    1 for t in self.items if (t.get("verify") or {}).get("result") == "not_seen"
                ),
            },
            "sla_minutes": FLOOR_SLA_MINUTES,
            "verify_after_minutes": VERIFY_AFTER_MINUTES,
        }
