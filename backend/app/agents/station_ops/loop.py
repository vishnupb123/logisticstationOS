"""The multi-agent orchestrator: five specialist agents (Inbound, Sort & Stow,
Outbound, Dispatch, Quality & HV) coordinated by one loop.

Each cycle:
1. **Sense** — every specialist's detectors read the twin (known info only).
2. **Reflex** — cheap, low-risk coordination happens immediately (notify late
   drivers, send a standby for a no-show, prioritise at-risk routes, remind
   drivers to swipe, re-sequence the yard, reinforce the HV cage).
3. **Plan** — for risks that need a scarce or trade-off lever, the owning
   specialist proposes candidate plans; each is evaluated by *robust*
   counterfactual simulation over belief futures (counterfactual.py).
4. **Arbitrate** — the orchestrator walks risks in severity order and commits
   the flex (VET) pool and lever kinds as it goes, so two agents can't both
   spend the same people or fight over the same lever in one cycle; a
   deferred request is logged, not silently dropped.
5. **Act / recommend** — `autopilot` applies to the twin only; `advise`
   (copilot) queues recommendations for a human to approve; `observe` only
   reports. Nothing here can touch anything outside the in-memory twin.
6. **Learn** — every evaluation goes to the playbook, conditioned on the
   situation; levers with a consistently negative record are skipped.

`handle_goal` lets the chat assistant hand the orchestrator a goal ("fix stow
WIP", "protect OTD") that is pursued even below normal alert thresholds.
"""

from collections.abc import Callable
from contextlib import nullcontext
from itertools import count
from typing import Literal

from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.agents.schemas import EvidenceCategory
from app.agents.station_ops import playbook
from app.agents.station_ops.counterfactual import (
    Evaluation,
    Outcome,
    applied_log,
    belief_configs,
    evaluate_prepared,
)
from app.agents.station_ops.detectors import AGENT_LABEL, OWNER, Risk, detect_risks
from app.agents.station_ops.mitigations import (
    ADVISORY,
    AUTONOMOUS_KINDS,
    EFFICIENCY_RISKS,
    candidates_for,
    reflexes_for,
)
from app.simulation.station_ops.action_policy import floor_lag, is_floor
from app.simulation.station_ops.model import Intervention, StationOpsTwin, clock
from app.simulation.station_ops.snapshot import StationOpsSnapshot, build_snapshot

Mode = Literal["observe", "advise", "autopilot"]
COOLDOWN_MINUTES = 45
REFLEX_COOLDOWN = 10
#: Per-instance sudden events: the detector excludes ones already handled,
#: so they are answered every cycle without a cooldown.
_IMMEDIATE = {
    "wave_checkin_upcoming",
    "driver_late",
    "cart_misstaged",
    "bag_left_in_aisle",
    "van_grounded",
    "truckfile_changed_since_plan",
    "gtdr_open",
    "finger_full_bay",
    "damaged_pending_approval",
    "late_volume_at_pick_start",
    "rotation_violation",
    # v2.1: swipe-to-finish reminders and the loaders' flow-balance asks are
    # cheap, reversible coordination — act on them as soon as they show
    "pending_swipe",
    "induct_behind_stow",
    "flow_balance_restored",
    # v2.2: watch a linehaul with weather on its route (detector skips watched)
    "linehaul_weather_risk",
}
#: Offers take ~an hour to be answered; don't stack them every cycle.
REFLEX_COOLDOWN_BY_TYPE = {
    "next_day_staffing_gap": 30,
    "vsa_queue": 15,
    "network_missort_backlog": 30,
    "unload_sequence_conflict": 20,
}
ADVISORY_COOLDOWN = 240
#: v2.3: the agents refresh tomorrow's truckfile on their own every hour.
TRUCKFILE_REFRESH_MINUTES = 60
MIN_GAIN_SCORE = 0.25
MIN_EPISODES_TO_SKIP = 5
_ids = count(1)


class AgentAction(BaseModel):
    id: int = 0
    minute: float
    clock: str
    mode: Mode
    agent: str
    agent_label: str
    risk: Risk
    kind: Literal["reflex", "plan", "advisory", "observe", "goal"] = "plan"
    baseline: Outcome | None = None
    evaluations: list[Evaluation] = []
    learned_skips: list[str] = []
    deferred: list[str] = []
    chosen: str | None = None
    chosen_interventions: list[Intervention] = []
    applied: bool = False
    applied_effects: list[str] = []
    advisory: str | None = None
    rationale: str
    status: Literal["applied", "pending", "dismissed", "held", "reported", "on_floor"] = "reported"
    #: A person approved/dismissed it (kept visible in the work-item inbox).
    decided_by_person: bool = False
    #: v2.3: floor instructions issued for its physical part (FL-…); the action is
    #: "on_floor" until they are done on the floor.
    floor_tasks: list[str] = []
    #: v2.3: raised from the chat assistant — always a recommendation, never applied.
    from_chat: bool = False


def execute(
    twin: StationOpsTwin,
    iv: Intervention,
    *,
    source: str,
    requested_by: str,
    action: "AgentAction | None" = None,
    simulate_floor: bool = False,
) -> str:
    """Carry out one decided action (v2.3 action policy). A system change or an
    automatic message applies now; a physical change only issues a floor
    instruction — the twin changes when it is done on the floor (on autopilot
    the simulated floor team does it after `floor_lag(kind)` minutes)."""
    if is_floor(iv.kind):
        from app.agents.station_ops.mitigations import _label

        try:
            title = _label(iv.kind, iv.amount, iv.params)
        except (KeyError, IndexError):
            title = iv.kind.replace("_", " ")
        if iv.target and iv.kind not in ("move_associates",):
            title += f" — {iv.target}" if iv.target not in title else ""
        task = twin.floor_tasks.issue(
            iv.model_copy(update={"source": source}),
            title=title,
            requested_by=requested_by,
            action_id=action.id if action else None,
        )
        if action is not None:
            action.floor_tasks.append(task["id"])
        if simulate_floor:
            lag = floor_lag(iv.kind)
            if lag <= 0:
                twin.floor_tasks.complete(task["id"], "simulated floor team (autopilot, twin only)")
                return f"floor instruction {task['id']} issued and done: {title}"
            twin.floor_tasks.complete_later(
                task["id"], lag, "simulated floor team (autopilot, twin only)"
            )
            return f"floor instruction {task['id']} issued: {title} (floor team, ~{lag:.0f} min)"
        return f"floor instruction {task['id']} issued: {title} — waiting to be done on the floor"
    rec = twin.apply(iv.model_copy(update={"at_minute": twin.now_minute, "source": source}))
    return rec["effect"]


def list_interventions(twin: StationOpsTwin) -> list[Intervention]:
    return applied_log(twin)


class StationOpsAgentLoop:
    def __init__(
        self,
        mode: Mode,
        session_factory: Callable[[], Session] | None = None,
        futures: int = 2,
        lock=None,
    ):
        #: Guards every read/write of the live twin when another thread is
        #: stepping it (the runtime session); simulations run outside it.
        self.lock = lock or nullcontext()
        self.mode = mode
        self.session_factory = session_factory
        self.futures = futures
        self._last: dict[str, float] = {}
        #: Seek/fast-forward: reflexes only, no counterfactual planning.
        self.reflex_only = False
        self.actions: list[AgentAction] = []
        self.current_risks: list[Risk] = []

    # --- learning ---------------------------------------------------------------

    def _priors(self, risk: Risk, twin: StationOpsTwin) -> dict[str, dict]:
        if self.session_factory is None:
            return {}
        situation = playbook.situation_key(risk, [a["kind"] for a in twin.applied])
        with self.session_factory() as s:
            return {
                x["lever_key"]: x
                for x in playbook.learned_effectiveness(s, risk.risk_type, situation)
            }

    def _record(self, risk: Risk, evaluations: list[Evaluation], twin: StationOpsTwin) -> None:
        if self.session_factory is None or not evaluations:
            return
        with self.session_factory() as s:
            playbook.record(
                s,
                risk,
                evaluations,
                scenario=twin.config.name,
                seed=twin.config.seed,
                applied_kinds=[a["kind"] for a in twin.applied],
            )
            s.commit()

    # --- main cycle -------------------------------------------------------------

    def _base(self, risk: Risk, twin: StationOpsTwin) -> dict:
        return {
            "id": next(_ids),
            "minute": twin.now_minute,
            "clock": clock(twin.now_minute),
            "mode": self.mode,
            "agent": risk.agent,
            "agent_label": AGENT_LABEL[risk.agent],
            "risk": risk,
        }

    def step(self, twin: StationOpsTwin, snap: StationOpsSnapshot) -> list[AgentAction]:
        with self.lock:
            risks = detect_risks(twin, snap)
        self.current_risks = risks
        now = twin.now_minute
        new: list[AgentAction] = self.housekeeping(twin)
        flex_budget = twin.flex_remaining
        used_kinds: set[str] = set()
        waiting = self._pending_keys()
        for risk in sorted(risks, key=lambda r: (r.severity != "critical", -r.projected_impact)):
            reflex = reflexes_for(risk, twin, source=f"agent_{self.mode}")
            if reflex and self.mode == "advise":
                # a recommendation already waiting for a supervisor is not raised
                # again every cycle (one inbox item per decision)
                reflex = [
                    i
                    for i in reflex
                    if i.kind in AUTONOMOUS_KINDS or (i.kind, i.target) not in waiting
                ]
                waiting |= {(i.kind, i.target) for i in reflex}
            if reflex:
                cool = REFLEX_COOLDOWN_BY_TYPE.get(risk.risk_type, REFLEX_COOLDOWN)
                if risk.risk_type in _IMMEDIATE or (
                    now - self._last.get(f"reflex:{risk.risk_type}", -1e9) >= cool
                ):
                    self._last[f"reflex:{risk.risk_type}"] = now
                    new.append(self._reflex(risk, twin, reflex))
                if risk.risk_type not in _PLANNED:
                    continue
            if self.reflex_only:
                continue  # chapter jump: planned decisions resume when the jump lands
            cooldown = COOLDOWN_MINUTES if risk.risk_type in _PLANNED else ADVISORY_COOLDOWN
            if risk.risk_type not in _PLANNED and risk.risk_type not in ADVISORY:
                continue
            if now - self._last.get(risk.risk_type, -1e9) < cooldown:
                continue
            if any(
                a.status == "pending" and a.kind == "plan" and a.risk.risk_type == risk.risk_type
                for a in self.actions
            ):
                continue  # the supervisor hasn't decided the last plan for this yet
            self._last[risk.risk_type] = now
            action = self._plan(risk, twin, flex_budget, used_kinds)
            if action.applied or action.status == "pending":
                ivs = action.chosen_interventions
                flex_budget -= sum(
                    int(i.amount) for i in ivs if i.kind in ("add_stowers", "add_pickers")
                )
                used_kinds |= {i.kind for i in ivs}
            new.append(action)
        self.actions.extend(new)
        return new

    def _pending_keys(self) -> set[tuple[str, str | None]]:
        return {
            (i.kind, i.target)
            for a in self.actions
            if a.status == "pending"
            for i in a.chosen_interventions
        }

    def _reflex(self, risk: Risk, twin: StationOpsTwin, ivs: list[Intervention]) -> AgentAction:
        base = self._base(risk, twin)
        names = ", ".join(sorted({f"{i.kind.replace('_', ' ')}" for i in ivs}))
        if self.mode == "observe":
            return AgentAction(
                **base,
                kind="observe",
                rationale=f"Observe mode: would {names}.",
                chosen=names,
                chosen_interventions=ivs,
            )
        if self.mode == "advise":
            # driver / DSP messages go out on their own; everything else waits
            # for a supervisor (ADR-0009 amendment, 2026-11-18)
            auto = [i for i in ivs if i.kind in AUTONOMOUS_KINDS]
            rest = [i for i in ivs if i.kind not in AUTONOMOUS_KINDS]
            sent: list[str] = []
            if auto:
                with self.lock:
                    sent = [
                        twin.apply(
                            i.model_copy(
                                update={
                                    "at_minute": twin.now_minute,
                                    "source": "agent_autonomous",
                                }
                            )
                        )["effect"]
                        for i in auto
                    ]
            if not rest:
                return AgentAction(
                    **base,
                    kind="reflex",
                    chosen=names,
                    chosen_interventions=auto,
                    applied=True,
                    applied_effects=sent,
                    status="applied",
                    rationale="Driver / DSP message sent without waiting for approval "
                    "(informational, reversible — allowed in every mode).",
                )
            rest_names = ", ".join(sorted({i.kind.replace("_", " ") for i in rest}))
            return AgentAction(
                **base,
                kind="reflex",
                chosen=rest_names,
                chosen_interventions=rest,
                applied_effects=sent,
                status="pending",
                rationale=f"Low-risk coordination recommended: {rest_names}."
                + (f" Driver / DSP messages already sent: {'; '.join(sent)}." if sent else ""),
            )
        action = AgentAction(
            **base,
            kind="reflex",
            chosen=names,
            chosen_interventions=ivs,
            applied=True,
            status="applied",
            rationale="Immediate low-risk coordination (no simulation needed).",
        )
        with self.lock:
            action.applied_effects = [
                execute(
                    twin,
                    i,
                    source=i.source,
                    requested_by=f"{action.agent_label} (autopilot)",
                    action=action,
                    simulate_floor=True,
                )
                for i in ivs
            ]
        return action

    def _plan(
        self,
        risk: Risk,
        twin: StationOpsTwin,
        flex_budget: int,
        used_kinds: set[str],
        *,
        force: bool = False,
        recommend: bool = False,
    ) -> AgentAction:
        base = self._base(risk, twin)
        advisory = ADVISORY.get(risk.risk_type)
        if self.mode == "observe" and not force:
            return AgentAction(
                **base,
                kind="observe",
                advisory=advisory,
                rationale="Observe mode: risk reported, no evaluation run.",
            )
        if risk.risk_type not in _PLANNED:
            return AgentAction(
                **base,
                kind="advisory",
                advisory=advisory,
                status="reported",
                rationale="No simulatable lever for this risk; advisory only.",
            )
        priors = self._priors(risk, twin)
        cands, skips, deferred = [], [], []
        with self.lock:
            proposals = candidates_for(risk.risk_type, twin, source=f"agent_{self.mode}")
        for cand in proposals:
            key = "+".join(f"{iv.kind}:{iv.amount:g}" for iv in cand.interventions)
            p = priors.get(key)
            if p and p["episodes"] >= MIN_EPISODES_TO_SKIP and p["mean_score"] < 0 and not force:
                skips.append(
                    f"{cand.name} (mean score {p['mean_score']} over {p['episodes']} episodes)"
                )
                continue
            if cand.flex_needed > flex_budget:
                deferred.append(
                    f"{cand.name} (needs {cand.flex_needed} flex, {flex_budget} uncommitted)"
                )
                continue
            if {i.kind for i in cand.interventions} & used_kinds - {"move_associates"}:
                deferred.append(f"{cand.name} (lever already committed this cycle)")
                continue
            cands.append((p["mean_score"] if p else 0.0, cand))
        cands.sort(key=lambda x: -x[0])
        if not cands:
            return AgentAction(
                **base,
                learned_skips=skips,
                deferred=deferred,
                advisory=advisory,
                status="held",
                rationale="No eligible plan (all skipped from experience or deferred "
                "for resources).",
            )
        with self.lock:  # snapshot what is known; simulate outside the lock
            configs = belief_configs(twin, self.futures)
            applied = applied_log(twin)
        baseline, evaluations = evaluate_prepared(configs, applied, [c for _, c in cands[:6]])
        self._record(risk, evaluations, twin)
        if risk.risk_type in EFFICIENCY_RISKS:
            ok = [e for e in evaluations if e.delta_dea_pp >= -0.05 and e.delta_otd_pp >= -0.5]
            best = max(ok, key=lambda e: e.delta_dea_pp, default=None)
        else:
            best = (
                evaluations[0] if evaluations and evaluations[0].score >= MIN_GAIN_SCORE else None
            )
        if force and best is None and evaluations and evaluations[0].score > 0:
            best = evaluations[0]
        action = AgentAction(
            **base,
            baseline=baseline,
            evaluations=evaluations[:6],
            learned_skips=skips,
            deferred=deferred,
            advisory=advisory,
            chosen=best.name if best else None,
            chosen_interventions=best.interventions if best else [],
            status="held" if best is None else "reported",
            rationale=(
                f"Best of {len(evaluations)} plan(s) over "
                f"{evaluations[0].futures} belief future(s): "
                f"'{best.name}' — DEA {best.delta_dea_pp:+.2f}pp, OTD {best.delta_otd_pp:+.2f}pp, "
                f"timely-staged {best.delta_timely_staged_pp:+.2f}pp, {best.labor_hours:.1f} extra "
                f"labor h; robust score {best.score} (±{best.score_stdev})."
                if best
                else f"No plan cleared the minimum robust gain ({MIN_GAIN_SCORE}); "
                "holding — acting "
                "would cost more than it is expected to recover."
            ),
        )
        if best is None:
            return action
        if self.mode == "autopilot" and not recommend:
            with self.lock:
                for iv in best.interventions:
                    action.applied_effects.append(
                        execute(
                            twin,
                            iv,
                            source=f"agent_{self.mode}",
                            requested_by=f"{action.agent_label} (autopilot)",
                            action=action,
                            simulate_floor=True,
                        )
                    )
            action.applied, action.status = True, "applied"
        else:
            action.status = "pending"
        return action

    def handle_goal(self, twin: StationOpsTwin, risk_type: str, summary: str) -> AgentAction:
        """A goal from the chat assistant ("fix stow WIP"): pursue it now, even
        below the usual alert threshold — and *recommend* the best plan. A chat
        request never changes the station by itself (v2.3): stow WIP, induct
        rate and pick progress are what people do on the floor, so the answer
        is a recommendation a supervisor approves; its physical part becomes a
        floor instruction. Only driver / DSP messages go out on their own."""
        with self.lock:
            snap = build_snapshot(twin, 0)
            detected = {r.risk_type: r for r in detect_risks(twin, snap)}
        risk = detected.get(risk_type) or Risk(
            risk_type=risk_type,
            severity="info",
            category=EvidenceCategory.OBSERVATION,
            summary=summary,
            metric="dea",
            projected_impact=0,
            detected_at_minute=twin.now_minute,
            evidence={},
        )
        reflex = reflexes_for(risk, twin, source="agent_chat")
        if reflex and risk_type not in _PLANNED:
            prev, self.mode = self.mode, "advise"
            try:
                action = self._reflex(risk, twin, reflex)
            finally:
                self.mode = prev
        else:
            action = self._plan(risk, twin, twin.flex_remaining, set(), force=True, recommend=True)
        action.kind = "goal"
        action.from_chat = True
        self.actions.append(action)
        return action

    # --- v2.3: the agents' own upkeep -----------------------------------------------------

    def housekeeping(self, twin: StationOpsTwin) -> list[AgentAction]:
        """Hourly truckfile refresh (automatic, every mode but observe) and, on
        autopilot only, approving the drafted plan on the twin."""
        from app.agents.schemas import EvidenceCategory as EC

        out: list[AgentAction] = []
        now = twin.now_minute
        if self.mode == "observe":
            return out
        if now - self._last.get("truckfile_refresh", -1e9) >= TRUCKFILE_REFRESH_MINUTES:
            self._last["truckfile_refresh"] = now
            risk = Risk(
                risk_type="truckfile_refresh_due",
                severity="info",
                category=EC.OBSERVATION,
                summary="Hourly truckfile refresh: pull ferry status and network revisions "
                "into tomorrow's truckfile.",
                metric="next_day_readiness",
                projected_impact=0,
                detected_at_minute=now,
                evidence={},
            )
            iv = Intervention(kind="refresh_truckfile", at_minute=now, source="agent_autonomous")
            with self.lock:
                eff = twin.apply(iv)["effect"]
            out.append(
                AgentAction(
                    **self._base(risk, twin),
                    kind="reflex",
                    chosen="refresh truckfile",
                    chosen_interventions=[iv],
                    applied=True,
                    applied_effects=[eff],
                    status="applied",
                    rationale="Done without approval: a refresh only reads the latest "
                    "trip information into the truckfile (nothing is lost if it is wrong).",
                )
            )
        out.extend(_missing_parcels(self, twin))
        plan = twin.closeout.plan
        if self.mode == "autopilot" and plan and plan.get("status") == "draft":
            risk = Risk(
                risk_type="plan_awaiting_approval",
                severity="info",
                category=EC.OBSERVATION,
                summary=f"Tomorrow's plan v{plan['version']} is drafted and waiting for approval.",
                metric="next_day_readiness",
                projected_impact=0,
                detected_at_minute=now,
                evidence={"version": plan["version"]},
            )
            iv = Intervention(kind="approve_plan", at_minute=now, source="agent_autopilot")
            with self.lock:
                eff = twin.apply(iv)["effect"]
            out.append(
                AgentAction(
                    **self._base(risk, twin),
                    kind="reflex",
                    chosen="approve plan",
                    chosen_interventions=[iv],
                    applied=True,
                    applied_effects=[eff],
                    status="applied",
                    rationale="Autopilot acts on the simulated station only; in copilot a "
                    "manager approves the plan.",
                )
            )
        return out


def _missing_parcels(self: StationOpsAgentLoop, twin: StationOpsTwin) -> list[AgentAction]:
    """v2.4: for each missing (stow-buffered 60+ min) parcel, recommend searching
    the most likely bags first. A search is physical (floor class): it needs a
    person's approval and is done on the floor; on autopilot the simulated
    floor team does it (twin only)."""
    from app.agents.schemas import EvidenceCategory as EC

    out: list[AgentAction] = []
    now = twin.now_minute
    for rec in twin.dwell.open_items():
        n = len(rec["searches"])
        if rec.get("recommended_round") == n or twin.dwell.open_search(rec):
            continue
        bags = twin.dwell.recommended_bags(rec)
        if not bags:
            continue
        rec["recommended_round"] = n
        loc = twin.dwell.locate(rec)
        cover = next((c["cumulative"] for c in loc["candidates"] if c["bag"] == bags[-1]), None)
        risk = Risk(
            risk_type="parcel_missing",
            severity="warning",
            category=EC.OBSERVATION,
            summary=f"{rec['tracking_id']} has been stow buffered in {rec['aisle']} since "
            f"{rec['hamper_clock']} — missing.",
            metric="dea",
            projected_impact=1,
            detected_at_minute=now,
            evidence={"missing_id": rec["id"], "bags": bags, "coverage": cover},
        )
        iv = Intervention(
            kind="search_bags",
            amount=1,
            target=rec["id"],
            params={"bags": bags, "target": ", ".join(bags)},
            at_minute=now,
            source=f"agent_{self.mode}",
        )
        action = AgentAction(
            **self._base(risk, twin),
            kind="reflex",
            chosen=f"search {len(bags)} bag(s): {', '.join(bags)}",
            chosen_interventions=[iv],
            rationale=(
                f"{'Re-ranked after an unsuccessful search. ' if n else ''}"
                f"The parcels that dropped into the hamper with it were stowed into these "
                f"bags; together they cover about {cover or 0:.0%} of the likelihood, vs "
                f"searching all {loc['bags_in_aisle']} bags in the aisle."
            ),
            status="pending",
        )
        rec["agent_action"] = action.id
        if self.mode == "autopilot":
            with self.lock:
                eff = execute(
                    twin,
                    iv,
                    source="agent_autopilot",
                    requested_by=action.agent_label,
                    action=action,
                    simulate_floor=True,
                )
            action.applied_effects = [eff]
            action.status = "on_floor"
        elif self.mode == "observe":
            action.status = "reported"
        out.append(action)
    return out


_PLANNED = {
    k
    for k in OWNER
    if k
    in {
        "late_linehaul_rollover",
        "yard_congestion",
        "induct_capacity_shortfall",
        "stow_capacity_shortfall",
        "induct_line_down",
        "stow_wip_above_band",
        "stow_wip_below_band",
        "problem_solve_backlog",
        "routes_at_risk",
        "stow_coverage_gap",
        "late_trailer_after_cut",
    }
}
