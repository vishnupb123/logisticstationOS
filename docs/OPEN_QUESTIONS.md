# Open Questions Register

Status values: `unresolved` (no leaning yet), `leaning` (a tentative direction exists but isn't decided), `blocked` (needs an external input, e.g. a domain-owner sign-off).

## Domain

| Question | Why it matters | Current leaning | Status |
|---|---|---|---|
| What is the exact formula for DEA, OTD, Sort Compliance, FPY, FSAF, Timely Staged, and Route readiness? | Metrics can't move from `proposed`/`requires_validation` to `validated` without it (`docs/OPERATIONAL_DOMAIN_MODEL.md` §4) | None — must come from a domain owner or published generic industry definition, not invented | `blocked` |
| Should the synthetic reference station support more than one station profile (different aisle counts, cluster structure)? | Affects whether scenario config needs a "station profile" abstraction on top of "scenario" | Milestone 4 resolved this by folding layout directly into `ScenarioConfig.station_layout` — a "profile" would be a reusable layout shared across multiple scenario files; not built since the two shipped scenarios intentionally use the same layout and nothing yet needs a second one | `leaning` |

## Data architecture

| Question | Why it matters | Current leaning | Status |
|---|---|---|---|
| Exact event-ingestion mechanism (outbox table vs. append-only event table vs. something else) | Determined Milestone 2's core implementation | **Resolved 2026-10-31**: a single append-only `events` table (`backend/app/events/models.py`) with a replay-based projector (`backend/app/services/event_ingestion.py`) rebuilding current state from each entity's full event history on every write. See `docs/DATA_ARCHITECTURE.md` §"Event schema conventions". | `resolved` |
| Scenario/simulation-config file format (YAML vs. JSON vs. Python dataclass) | Blocked Milestone 4 implementation start | **Resolved 2026-10-31**: YAML, loaded into a typed Pydantic model (`app/simulation/config.py::ScenarioConfig`) — a malformed file fails loudly at load time with a field-level error. See `docs/DIGITAL_TWIN_SPEC.md` §"Configuration, not hardcoding". | `resolved` |
| When (if ever) does real streaming infrastructure (Kafka or similar) get introduced? | ADR-0004 defers it until justified by actual throughput/fan-out needs | Revisit when more than one consumer needs the same event stream independently, or induct-time latency requirements get strict | `unresolved` |
| Tests and local dev currently share one Postgres database/volume | Found in Milestone 2: pytest's schema fixture does `Base.metadata.create_all`/`drop_all` directly, independent of Alembic's own `alembic_version` bookkeeping table — running tests against the same database used for manual dev work (e.g. via `scripts/generate_synthetic_events.py --seed-db`) leaves Alembic's version table pointing at a revision whose tables pytest just dropped, so `alembic upgrade head` silently no-ops until `alembic_version` is manually cleared. Not a correctness bug in application code, but a real local-dev footgun. CI avoids it by ordering seed/export/dbt steps before pytest, not after. | Lean toward a separate `stationos_test` database (a second env-driven setting) once this starts actually costing someone time — low urgency while it's one developer on one machine who now knows about it | `resolved` (2026-11-07): `tests/conftest.py` now redirects `POSTGRES_DB` to `<db>_test`, created on demand, before any app import. This bit for real: a pytest run dropped every table the running app used, mid-session. |
| `backend/analytics/models/cleaned/_cleaned__models.yml`'s `accepted_values` test on `event_type` must be kept in sync by hand with `backend/app/events/event_types.py` | A new event type added to the application without updating the dbt test either silently isn't tested or (more likely) makes `dbt test` fail on real data that's actually fine — either way it's a manual step easy to forget | Lean toward generating the dbt test's value list from `event_types.py` once there's a second or third event type added (Cycle 2, Milestone 2b+) and the manual-sync cost is felt for real, rather than building a generator for a 7-item list now | `unresolved` |

## Agentic AI

| Question | Why it matters | Current leaning | Status |
|---|---|---|---|
| Custom orchestration state machine vs. LangGraph — final call | ADR-0005 starts custom; revisit condition is defined there | Revisit once 2+ agents need cross-agent checkpoint/resume behavior the custom machine is clearly straining to support | `leaning` |
| Which LLM provider(s) back the production `LLMProvider` abstraction (ADR-0008)? | Needed before Milestone 5 can run anything for real | **Resolved 2026-10-31** by project-owner decision: a local Ollama server, for true local-first inference. See ADR-0008's amendment. | `resolved` |
| Live verification of `OllamaProvider` against a real running Ollama server | Was only verified against a mocked HTTP layer | **Resolved 2026-11-08**: Ollama 0.40 installed via Homebrew, `qwen2.5:1.5b` pulled (new default — fits an 8 GB laptop). The Flow Intelligence Agent and the Station Operations Agent both completed real runs against it (schema-constrained JSON validated; Flow Intelligence ~9 s). Honest caveat: a 1.5B model's inferences are shallow and sometimes wrong — they stay labelled `inferred`/`hypothesis`, never mixed with deterministic numbers. Use `OLLAMA_MODEL` for a bigger model on bigger hardware | `resolved` |
| Dynamic, LLM-driven tool selection for agents whose evidence-gathering should vary by situation | The Flow Intelligence Agent always calls the same fixed five tools deterministically — no agent yet needs the LLM to choose among tools, so no permission-checking registry was built for that case | Build a real tool-permission-checking layer only when an agent actually needs variable tool selection (likely the Investigation Agent, Milestone 7+) — not speculatively now | `unresolved` |
| Exact memory/retrieval mechanism for past decision records | `docs/AGENTIC_ARCHITECTURE.md` §Memory sketches the shape but not the implementation | None | `unresolved` |

## Digital twin / RL

| Question | Why it matters | Current leaning | Status |
|---|---|---|---|
| Which narrow decision problem is the first RL target? | Blocked Milestone 6 design start | **Resolved 2026-10-31** by project-owner decision: aisle-level stow capacity and workload balancing under variable inbound flow (ADR-0007 amendment, `docs/RL_ENVIRONMENT_SPEC.md`). State/action/reward formalization remains open Milestone 6 work. | `resolved` |
| How is the digital twin calibrated/validated against *something* if there's no real operational data to compare against (by design, per the synthetic-data constraint)? | Affects whether "calibrated" can mean anything more than "internally consistent" | Lean toward validating internal consistency (conservation of parcels, queueing-theory sanity checks) rather than claiming real-world fidelity | `leaning` |
| Exact reward function for the first RL problem (aisle-level stow capacity/workload balancing) | Reward design is explicitly "open" in the RL spec; must be defined against `validated`/clearly-labeled `proposed` metrics only | **Implemented 2026-10-31**, and found wanting: `stowed_count - 0.5*max(backlog_delta,0) - 1.0*mean_hamper_occupancy` — the added occupancy-shaping term dominated the outcome over the two metric-contract-backed terms, and didn't serve the actual goal (PPO's jackpot-backlog outcome was never better than the baselines'). Revisit the weighting, or drop the shaping term and rely on a sparser but more aligned signal, before training again. | `leaning` |
| PPO trained against one fixed world instantiation (same scenario seed every training episode, only the policy's own action sampling varies) — does training with randomized/varied world seeds generalize better? | PPO's advantage vanished on the `tighter_capacity` held-out scenario; domain randomization during training is a standard technique for exactly this failure mode, not yet tried here | Try training across a distribution of seeds/scenario parameters next, before concluding the problem itself is intractable | `unresolved` |
| Should the trained PPO policy ever be wired into an agent as evidence (`docs/RL_ENVIRONMENT_SPEC.md` §"Relationship to the agentic layer")? | The current policy isn't demonstrably better than the rule-based baseline on the metric that matters — citing it as agent evidence now would overstate its value. Milestone 7 built the agent/RL coordination mechanism (`app/security/decision_service.py`) without using PPO at all, deliberately, reaffirming this | Not until the reward-design/generalization questions above are revisited with a clearer positive (or honestly negative) result | `leaning` |

## Predictive intelligence

| Question | Why it matters | Current leaning | Status |
|---|---|---|---|
| Should the jackpot-risk prediction (`app/predictive/jackpot_risk/`) ever be wired into an agent or the decision-governance pipeline as evidence? | The model has real signal (0.857 ROC-AUC on held-out episodes) but is trained on one scenario family of synthetic data, with moderate degradation on held-out scenario variations (0.72-0.73 ROC-AUC) — citing it as agent/decision evidence now would present a first, narrow result as more validated than it is | Not until it's evaluated against more scenario diversity, and/or a second predictive candidate area exists to compare the integration pattern against | `leaning` |
| Should the other five Milestone 8 candidate areas (inbound volume forecasting, stow bottleneck prediction, route readiness, dispatch delay risk, parcel reconciliation anomalies) be built next? | Route readiness and dispatch delay risk need Cycle 2 data that doesn't exist yet; the others are plausible but weren't attempted this milestone per its own "validate the pattern on one" non-goal | Build the next one only when a future milestone's own scope calls for it, not speculatively | `unresolved` |
| Real drift-monitoring implementation (beyond the written plan in `docs/PREDICTIVE_INTELLIGENCE_SPEC.md`) | No live/production inference loop exists yet to monitor — same reasoning OpenTelemetry was deferred (`docs/SYSTEM_ARCHITECTURE.md` §Observability) | Build once a real serving path exists, using the already-specified plan, not before | `unresolved` |

## Governance / security

| Question | Why it matters | Current leaning | Status |
|---|---|---|---|
| RBAC role model — what roles exist, who can approve what class of recommendation? | **Resolved 2026-10-31**: `operator`/`supervisor`/`admin` (`app/security/rbac.py`), a fixed role → eligible-decision-type table, checked by `approve_decision`/`reject_decision` before any mutation. | `resolved` |
| Real identity/auth behind RBAC's claimed `Role` | `rbac.py::check_can_approve` checks a role the caller *claims* — there is no login/session system yet to verify that claim, so anyone calling `approve_decision` can assert any role. A real remaining gap, not solved by Milestone 9's RBAC work, which only built the permission table itself | Build when a real user/auth system exists; until then, `approved_by`/`approver_role` are trusted inputs, not verified identity — document this prominently wherever the pipeline is described, don't let it read as "solved" | `unresolved` |
| Real risk/blast-radius model for decision types, beyond the Milestone 7 stub | `app/security/risk.py::evaluate_risk` currently hardcodes every decision type as `simulation_only`/reversible, which is honest today (nothing acts on a live system) but won't scale once a decision type's blast radius actually varies | Build a real model when a second decision type with a genuinely different risk profile is added, not speculatively now | `unresolved` |
| Real drift-monitoring/distributed-tracing implementation beyond Milestone 9's minimal first cut | `app/core/tracing.py` is a local console-only exporter — correlates multi-step operations within one process, but there's still no real network/process hop to call genuinely "distributed" | Revisit once an actual hop exists (a future API consumer, a future worker process), not before | `unresolved` |
| Project license | Affects public-repo readiness | None — flagged in `README.md` | `unresolved` |
| Project/station branding (is "Station NOVA-1" the permanent fictional identity, or a placeholder?) | Cosmetic but referenced across docs/code once simulation starts | Treat as the working default until told otherwise | `leaning` |

## Frontend / API

| Question | Why it matters | Current leaning | Status |
|---|---|---|---|
| Should `/agents/flow-intelligence/run` support a `FakeLLMProvider` dev-mode flag, so exercising the AI investigations view doesn't depend on whether Ollama happens to be running? | `FakeLLMProvider` is explicitly "test-only, never a silent runtime default" (`docs/AGENTIC_ARCHITECTURE.md`) — adding a flag that lets an HTTP caller opt into it would be a real, deliberate exception to that rule, not a given | Lean toward no: the existing LLM-unreachable fallback (deterministic findings + `interpretation_error`) already gives the frontend something real and honest to render either way; the fallback output is now persisted, so the view renders it after a reload too | `leaning` |
| Should `AgentExecutor`'s fallback path start persisting its output to the audit row (currently only `error` is recorded on a FAILED execution)? | Found while building Milestone 10 Part 1's `/agents/flow-intelligence/run` — the API route compensates by returning the in-memory result directly; Part 2's frontend compensates again by seeding its query cache from that response, so a page reload after navigating away would still honestly show "no findings" for a fallback run | Revisit deliberately if a reload-surviving view of a fallback's output is ever actually needed; two independent workarounds (API + frontend) without fixing the root cause is a real, if currently tolerable, smell | `resolved` (2026-11-07): fixed at the root, in `repository.mark_failed(..., fallback_output=...)`. Status stays `FAILED`. Both workarounds removed, and an e2e test checks that findings survive a reload. |
| Should a permanent frontend test suite (Playwright or similar) be committed? | Milestone 10 Part 2's verification was real but scratch — a one-off driver script, removed after use, not a repeatable test suite. All 4 real bugs it caught (frontend/README.md) would regress silently without one | Lean toward yes, once the frontend's view set stabilizes rather than before — building a test suite against views still likely to be reshaped is premature; `/run-skill-generator` could capture the verification approach as a reusable project skill in the meantime | `resolved` (2026-11-07): `frontend/e2e/`, 15 Playwright tests against the running stack. |
| Should `/rl/evaluate` ever expose the trained PPO policy (or a future better-performing one) to the frontend? | The RL Policy Comparison view only offers the two baselines, deliberately (`docs/API_REFERENCE.md`) — unchanged by Part 2 | Not until the reward-design/generalization questions in the "Digital twin / RL" section above are revisited with a clearer result | `leaning` |

## How to resolve one of these

Update the row's status and leaning in this file, and if the resolution is a significant, hard-to-reverse architectural choice, promote it to a new ADR in `docs/adr/` rather than just editing this register — this file is for tracking the unknown, not for recording the decided.

## Station Operations (2026-11-08, ADR-0011)

| Question | Why it matters | Current thinking | Status |
|---|---|---|---|
| Are the station metric definitions (DEA, OTD, sort compliance, timely staged, scan compliance, est. stow WIP compliance) right? | They drive the agent's risk detection and plan scoring | Implemented as `proposed` drafts (`app/simulation/station_ops/snapshot.py::METRIC_DEFINITIONS`); DEA follows a public MIT-thesis description. Needs domain-owner sign-off before `validated` | `unresolved` |
| What should the plan-scoring weights be (ΔDEA ×1, ΔOTD ×0.5, ΔTimely staged ×0.25, −0.02/labor-hour)? | They decide what the agent recommends | Proposed, versioned (`SCORE_VERSION`), stamped into every decision record | `unresolved` |
| Real ferry/operator status feed for the truckfile refresh | The daily job currently uses a seeded synthetic provider | Implement a `FerryStatusProvider` adapter against an operator's published feed/API within its terms — never scraping, never in this public repo with real data | `unresolved` |
| Should advise-mode recommendations from the *live stream* be sendable to the approval queue directly? | Today only a persisted investigation (`POST /agents/station-ops/run`) creates decision records | Leaning yes, via the same `propose_from_action`, once there's a reason to prefer it over a persisted run | `leaning` |
| What exactly is on a GTDR (Global Trailer Dock and Release — confirmed by the owner 2026-11-12), and when is one required? | The close-out models it as the supervisor's record of an irregular trailer (late inbound, outbound pallet truck released) | Meaning confirmed; field set is still proposed (`closeout.py::_new_gtdr`) | `leaning` |
| VET/VTO acceptance behaviour (VET 50% × lead-time factor, VTO 65%, ~60-min response) | Drives how early the planner must offer VET | Proposed assumptions in `CloseoutConfig`; associates choose in the sim, nothing is decided for them | `unresolved` |
| VSA defect rates (5% fixed on site, 2% grounded), wrong-staging-scan rate (5%/route), forgotten-bag rate (5%/route) | They shape OTD/DEA and the floor/yard agents' value | Proposed `config.py` defaults; tune with real distributions if ever available | `unresolved` |
| Job-rotation rule (≤2 consecutive days in the same role) | The next-day assignment enforces it | Proposed `CloseoutConfig.max_consecutive_same_role`; real rules vary by site and role | `unresolved` |

## StationOS v2 (2026-11-13, ADR-0014/0015/0016, HANDOFF_V2 §16)

Answers move an item from `observed`/`proposed` to `documented`; record the date.

| # | Question | Current assumption | Status |
|---|---|---|---|
| Q1 | Is a shadow evaluation on real (exported, never committed) data ever in scope? | No — synthetic only; needs ADR-0017 first | Open |
| Q2 | Non-identifying scale ranges for presets (packages/cycle, routes, associates, lines/fingers) | 12k normal day; `scale` up to 3× | Open |
| Q3 | Which 5 metrics define pilot success? | DEA, OTD, Stow WIP compliance, staffing gap, expired work items | Open |
| Q4 | What do the SWA and OTR labour groups do? | OTR = outbound/yard support 08:00–13:30; SWA not simulated (0) | Open |
| Q5 | The indirect allowance behind "TPH with/without 5s" | 8% (`SettingsConfig.indirect_allowance`) | Open |
| Q6 | Meaning of the "XPT" leg and the unexplained held sub-reason | Not modelled | Open |
| Q7 | Are belt gaps ≥120 s counted as downtime stops? | No — only 20–120 s gaps (documented rule taken literally) | Open |
| Q8 | Downtime DPMO inclusions (low-volume operators, induct-code family) | Not applied | Open |
| Q9 | VET/VTO acceptance rule and typical sign-up window length | Rotation-aware acceptance; 180-min window; submit rate 45%/60% × lead factor | Open |
| Q10 | What makes a path "disallowed"; what drives High vs. Low rotation priority? | Heavy path on ≥2 of last 3 days; High = 3 heavy/same days | Open |
| Q11 | Should the pre-shift plan re-plan automatically from call-outs? | Shown on request (Shift Plan → Pre-Shift) | Open |
| Q12 | Network goal for Est. Stow WIP Compliance | 70% | Open |
| Q13 | Should next-day pick be modelled? | Work group exists in the plan; not simulated | Open |
| Q14 | Is the stow target per hour station-level or per stower? | Stow FPH station-level (documented target formula); PPH per stower 220 (proposed) | Open |
| — | Stow buffer (container fill + transport) 10–24 min; stow drain 30 min after pick start | Proposed; calibrates a healthy WIP to the documented 15–30 min band | Open |
| — | Work-item SLA minutes and category mapping | Proposed (`work_items.KIND_MAP`) | Open |

## StationOS v2.1 (2026-11-18, ADR-0014 amendment)

Answered by the owner (now `documented`): swipe to finish is the departure, and a swipe after the wave end is late; sequencing follows induct end; the regular break plan is 05:30–06:00 and 08:30–09:00; induct fast start is 7 min to the first package; the flow-balance practice (smalls first / slow loaders / stop a belt); the NC flexi-belt flow; aisles of two facing zones with 2–3 aisles per stower; zones A1–A26 and B1–B68.

| # | Question | Current assumption | Status |
|---|---|---|---|
| Q15 | How long does sequencing take? | 30 min (the gap between induct end and pick & stage start on a site's ops clock) | Open |
| Q16 | Wave count and length on a regular day | 5 waves of 20 min from 10:50 | Open |
| Q17 | How often do drivers forget to swipe, and how fast are they chased? | 6% forget; chased after 12–40 min; 3 min after a reminder | Open |
| Q18 | How much faster is a smalls-first mix, and how long does it run? | Size induct multipliers XS 0.78 / S 0.88 / M 1.08 / L 1.35; reverted when WIP is back in band | Open |
| Q19 | NC rates and share | 3% non-conveyable; NC belt 450 PPH; manual NC stow 120 PPH | Open |
| Q20 | Routes per zone and how routes spread over the floor | About 2 route slots per zone; each wave spread across the floor | Open |
| Q21 | Is induct fast start per belt or per site, and is it a defect count or a %? | Per belt, shown as % of belts | Open |
| Q22 | Indirect HC rules beyond "1 pusher per 3 induct" | Only that rule | Open |
| Q23 | Trip stop times carry a source tag (A / M / Y). What exactly does each mean? | A = automatic (geofence), M = manual entry, Y = yard gate scan — observed labels, inferred meaning (v2.2) | Open |
| Q24 | Weather thresholds: at what wave height / wind / gust does the site expect ferry delays or slower road legs? | Proposed: waves ≥2.5 m possible delays, ≥4 m disruption likely; wind ≥50 km/h or rain ≥6 mm/h slows road ×0.85; gusts ≥80 km/h high-sided risk ×0.75 | Open |
| Q25 | The trip's CPT: which time does the station care about for an inbound trailer? | Shown as "Needed by: induct end" (proposed) and flagged when the ETA is later | Open |
| Q26 | Should a weather risk on an inbound trip trigger more than the watch list (e.g. a pre-planned force induct or unload re-sequence)? | Agent watches the trip and advises an ETA check / unload pre-plan; nothing else automatic | Open |
| Q27 | The supervisors' calculators: are the task rates, shares (which tasks scale with the automated-line share), staff-hours groups and TPH targets right for the site? On the pick & stage sheet, the "VTO can offer" cell equals required − on site; is that meant as a VET need? | Formulas reproduced from the owner's sheets and checked against their numbers (TPH = volume ÷ total hours; SPH = volume ÷ direct hours; hours to bridge = volume ÷ target − hours; task HC = volume share ÷ (rate × window); pick heads = routes × RCT ÷ minutes; progress = HC × minutes − lists × RCT). Defaults proposed; the on-site gap is shown as "VET needed" when short and "VTO possible" when over (v2.3) | Open |
| Q28 | How long does a floor change take to happen, how long should an instruction stay open, and when should its effect be checked? | Proposed: floor lag per action, 0–6 min (autopilot only; 0 where the twin already models the walk), instruction SLA 30 min, effect check 15 min after done on the floor (v2.3) | Open |
| Q29 | How should tomorrow's staffing options be chosen, and which headcount model is right? The rate-arithmetic `needs()` (with a 1.2 buffer, used for readiness) and the hourly labour plan (used for VET/VTO) can disagree | Options lean / balanced / safe staff for 0 / 50 / 100 % of the at-risk linehaul volume on the hourly plan; rule (proposed): lean if nothing is at risk, safe if over 15 % of OFD, otherwise balanced. Readiness still uses `needs()` (v2.3) | Open |
| Q30 | Associate performance: which history may StationOS keep, for how long, and who may see per-associate rows (privacy, works council)? | History is synthetic and display-only. It is used for deployment suggestions only and never for ranking or discipline. Per-associate rows are for the manager role (claimed, not authenticated) (v2.3) | Open |
| Q31 | Is it right that the agents refresh the truckfile hourly and keep the watch list without approval? | Yes per the owner (truckfile); watch list added because it only changes StationOS's own view (v2.3) | Open |
| Q32 | The site's GTDR procedure: which checks belong to the outside and the inside phase, who signs, and which trucks need it (do skip trucks)? | Generic checklist built from public yard-safety guidance (HSE / HSA loading-bay guidance): arriving = outside (gate, docking, brake, restraint, keys) then inside (restraint light, door, seal, trailer check); leaving = inside (load secured, door, new seal) then outside (restraint off, keys, walk-around, release, gate). PM associate does the phases, the supervisor files the record. Every truck type gets both phases (v2.4) | Open |
| Q33 | How often do tomorrow's linehauls arrive the day before, and does the PM associate unload them or leave them on the trailer? | Trips planned for this evening arrive ±20 min; any other road trip has a 20 % chance of coming early at a random PM time (no pattern). The PM associate unloads at 900 parcels/h between other work; leftovers are handed over (v2.4) | Open |
| Q34 | PM associate times and rates: shift window, minutes per bag location / aisle refill / pallet stack / cardboard load, compactor and pallet-trailer capacity, pallet and skip truck windows | Proposed (`PmShiftConfig`): 10:00–21:00; 0.15 min per bag location, 2.5 min per aisle refill, 3 min per pallet stack (15 pallets), 6 min per cardboard load (700 parcels); compactor 14 loads; pallet trailer 26 stacks (v2.4) | Open |
| Q35 | Leader rota: the times of the night, morning and PM shifts | Owner-described head counts (night ≥2 supervisors + 1 manager; morning 1 + 1; PM 1 + 1 + 1 associate); times proposed: night 01:00–11:30, morning 09:00–17:30, PM leaders 14:00–22:30; the PM associate 10:00–21:00 (starts during pick & stage to re-open bag locations) (v2.4) | Open |
| Q36 | Missing parcels: how often does a parcel slip into the wrong bag, how is a handful grabbed, and can the site export hamper-drop and stow-scan times? | A parcel counts as missing only when parcels that dropped into the hamper after it were already stowed; in a backed-up hamper it is reported as backlog, not searched. 0.3 % of small parcels slip into the bag of a parcel just ahead of them in the hamper (within the next 3). The locator weights the hamper cluster by order and time (proposed heuristic). On the twin, the true bag is in the top 3 for ~88 % of cases and the top 5 for ~99 %, against ~34 bags per aisle. The twin uses the same mechanism the locator assumes, so this is an upper bound; it needs calibrating against real found-in records (v2.4) | Open |
| Q37 | Is a wrong-bag scan (FSAF) always caught by the bag scan? | Yes per the owner: the stower must scan the correct bag before the next parcel (+8 s); stower errors no longer leave parcels in the wrong place in the twin (v2.4) | Answered |
