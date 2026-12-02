# ADR-0009: Human approval and governance

**Status**: Accepted; implemented (not revisited) by Milestone 7 — see "Implementation note" below.

## Context

StationOS's agentic and RL layers will eventually produce recommendations (and, in RL's case, learned policies) about operational decisions. Without an explicit governance stance, there's real risk of "the agent suggested it, so the system just did it" creeping in as a convenience during implementation.

## Options considered

1. **Let sufficiently-confident agent/RL output act directly (e.g., auto-apply a recommendation above some confidence threshold).** Rejected outright: StationOS's founding brief is explicit that it must not autonomously control physical operations, employee allocation, workforce decisions, parcel handling, or dispatch, regardless of confidence. A confidence threshold is a tuning knob on an approach that's disallowed in principle, not a safer version of it.
2. **Human approval required for everything, with no differentiation by risk/reversibility.** Simpler, but likely to become either a bottleneck that gets worked around, or a rubber-stamp step that provides governance in name only.
3. **A governed pipeline — policy engine, constraint validation, risk evaluation, then role-appropriate human approval, with a permanent audit record — gating every operationally consequential recommendation, with hard constraints enforced structurally rather than as reward/confidence tuning.** Chosen.

## Decision

Every operationally consequential recommendation from the agentic layer or the RL layer passes through Layer 5 governance (`docs/SECURITY_AND_GOVERNANCE.md`) before any real-world effect: policy engine → constraint validation → risk evaluation → human approval → audit record. Safety, physical, labour, and authorisation constraints are hard constraints enforced at the environment/governance level (e.g., action masking in RL, eligibility rules in the policy engine), never expressed as something a learned policy or an agent's confidence score could override.

## Rationale

This is the project's clearest non-negotiable principle, stated multiple times in the founding brief in different words. Encoding it as an ADR makes it a structural commitment future implementation work is checked against, not a value that has to be re-derived from first principles each time a new feature is built.

## Consequences

- No feature, however convenient, may skip the approval gate for an operationally consequential action — this must be treated as a correctness bug if it happens, not an optimisation.
- Layer 5 (RBAC, policy engine, audit) must exist before any agent/RL output is wired to anything beyond simulation or read-only recommendation display (reflected in the roadmap: Milestone 7 before any "act on this" capability).
- Risk evaluation requires a notion of blast radius/reversibility per recommendation type — this needs its own design work, tracked as an open question.

## Risks

- Over-applying the approval gate to low-stakes, easily-reversible suggestions (e.g., "here's a dashboard insight") could create unnecessary friction — mitigated by scoping "operationally consequential" to actions with real-world physical/workforce/dispatch effect, not every piece of agent output.

## Revisit conditions

This governance stance is not expected to be revisited by convenience; it would only change via a deliberate, explicit decision with its own new ADR, not as a side effect of unrelated feature work.

## Implementation note (2026-10-31): the governance pipeline, built

Milestone 7 implements the pipeline this ADR describes (`backend/app/security/`): `policy_engine.py` (eligibility/constraint checks, rule-based by design — a policy engine that itself needed training would be the thing it's supposed to check), `risk.py` (a minimal, explicitly-labeled stub — every decision type so far only affects the digital twin, so "blast radius" is honestly `simulation_only` and reversible by construction; a real blast-radius model per the Consequences section above is still open, tracked in `docs/OPEN_QUESTIONS.md`), `repository.py` (the approval/audit persistence, `DecisionRecord`), and `decision_service.py` (the coordination logic connecting agent evidence, RL-environment-based candidate evaluation, and the policy engine).

The structural guarantee this ADR calls for — "no path lets a recommendation become acted on without approval" — is enforced in code, not just documented: `record_observed_outcome` raises if the `DecisionRecord` isn't `APPROVED`, and `approve_decision`/`reject_decision` both raise if the record isn't still `PENDING_APPROVAL` (no re-deciding a decided record). RBAC (who is allowed to approve) remains Milestone 9 — `approved_by` today is a plain string, not a checked role, matching this ADR's own sequencing note above ("Layer 5... must exist before any agent/RL output is wired to anything beyond simulation," not "RBAC must exist first" — the approval *gate* exists now, role-checking who may use it is the remaining piece).

## Implementation note (2026-10-31): RBAC and shadow mode, built

Milestone 9 closes the gap the previous note named. `backend/app/security/rbac.py` adds `Role` (`operator`/`supervisor`/`admin`) and a fixed, auditable role → eligible-decision-type table; `repository.py::approve_decision`/`reject_decision` now call `rbac.check_can_approve` before mutating anything, and persist the approver's claimed role (`DecisionRecord.approver_role`) alongside `approved_by`. This is deliberately a role the identity *claims* and is checked against a fixed table, not backed by a real login/session system (none exists yet) — the Consequences section above already anticipated this sequencing ("Layer 5... must exist before" — RBAC is the next layer on top of the governance pipeline, not a precondition for it existing at all).

Also added: shadow-mode proposals (`DecisionRecord` status `shadow`, set by `decision_service.py::propose_decision(..., shadow=True)`) — a decision that can never be approved, rejected, or have an outcome recorded, by the same structural mechanism (every status-changing function only accepts `pending_approval` as a starting point), satisfying this milestone's "shadow-mode evaluation support, keeping recommendations visibly separate from anything executed" deliverable without adding a second parallel guard to maintain.

Real remaining gap, honestly stated: there is still no verified identity behind a claimed `Role` — anyone calling `approve_decision` can assert any role. This is a known, explicit limitation (`docs/OPEN_QUESTIONS.md`), not something this milestone claims to have solved; a real auth system would supply the verified `Role` this module already expects, without this module's own checking logic needing to change.

## Amendment (2026-11-18): autonomous driver / DSP messages

The owner decided that the Station Operations agents send **driver and DSP messages** on their own in every mode, advise included, without waiting for a supervisor's approval. These are wave and check-in reminders, swipe-to-finish reminders, and leave-early warnings for traffic. The allow-list is `app/agents/station_ops/mitigations.py::AUTONOMOUS_KINDS` (`notify_drivers`, `notify_swipe_finish`).

- **Why.** These messages are informational and reversible, and their value is in their timing. A swipe reminder that waits for an approval arrives after the wave has ended.
- **Still governed.** Each message is applied with source `agent_autonomous`, logged in the agent feed and audited like any other action.
- **Everything else still needs approval** in advise mode. That covers moving people, spending labour hours, opening lines, extending the cut, force induct, changing the induct mix or pace, stopping belts, wave moves and standby drivers.
- **Scope.** This applies to the in-memory twin. Sending real messages to real drivers needs a new ADR on integration, identity and consent. This amendment only says that such a message would not need a per-message approval.

## Amendment (2026-12-01): who does what — auto, system, floor (v2.3)

The owner clarified the central point of the product: StationOS is a **digital record** of the station. Stow WIP, induct rate and pick progress are consequences of what associates physically do. A button, an agent or a chat request cannot change them. So every action kind now has exactly one class (`app/simulation/station_ops/action_policy.py`):

- **auto.** The agents do it on their own in every mode except observe, because nothing is lost if it is wrong.
  - Driver and DSP messages (`notify_drivers`, `notify_swipe_finish`, as in the 2026-11-18 amendment).
  - StationOS's own data upkeep: the **hourly truckfile refresh** (`refresh_truckfile`, owner decision) and the linehaul watch list (`watch_trip`).
  - `AUTONOMOUS_KINDS` is now derived from this class.
- **system.** A change to a plan or a station system: VET/VTO offers and windows, cycles, pick start, routes and waves, standby drivers, replacement vans, the rotation, re-plans and **tomorrow's shift plan** (`approve_plan`).
  - It needs a person's approval. Once approved it is the change, so the record updates immediately.
  - A person pressing the button counts as that person's decision.
  - The close-out no longer posts VET/VTO offers by itself. The plan only *recommends* them (`offers_recommended`).
- **floor.** A physical change: moving or swapping associates, the loaders' mix or pace, stopping a belt, opening a spare line, force induct, the unload order, restaging, sweeps, scrubs and yard marshals.
  - Approving one, or pressing its button, only **issues a floor instruction** (`floor_tasks.py`). This is a work item of kind `floor_action` that carries the physical steps.
  - The record changes when a supervisor marks it **done on the floor**.
  - `VERIFY_AFTER_MINUTES` (15) later, StationOS compares the metric the action was meant to move (induct rate, stow rate or stow WIP) with its value at that moment, and records *effect seen / not seen*. That is an observation, not proof of cause.
  - An instruction nobody carries out expires with its work item, and nothing changes.
  - On autopilot (twin only), the simulated floor team carries it out after a per-action lag (`floor_lag`, proposed, 0–6 min). The lag is 0 where the twin already models the physical time itself: a restage sends the nearest associate with a walk time, and a sweep or a yard marshal takes a real associate off their task. Counterfactual evaluation schedules floor levers at `now + floor_lag(kind)` for the same reason.

**Chat goals only recommend.** In every mode, "fix stow WIP", "protect DEA" and "protect OTD" are planned now, but the result is a *pending recommendation*. The reply says what to do, which part is physical and what needs approval. A standby driver from "protect OTD" is now a recommendation too. Direct chat commands ("load more smalls") are the person's own decision: system ones apply, and floor ones issue an instruction.

**Named people.** Recommendations that move people name them (`move_associates.params.who`). When stowers outpace the loaders (stow WIP below band, or induct below its target), the Sort & Stow agent can propose `swap_associates`: the slowest loader this shift changes places with an associate on shift who loaded at least 12 % faster in previous shifts (like for like, `associates.best_replacement`). It is a floor action. Individual performance is used for deployment suggestions and coaching only. It is never used for automated ranking, discipline or pay, and a person decides every move.

**Live data.** With live data, nothing is applied by a button for floor actions at all. The data itself shows whether the change happened, and the same effect check applies.
