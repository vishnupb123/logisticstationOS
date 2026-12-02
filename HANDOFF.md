# StationOS — Engineering Handoff

> **Building v2?** Start with [`HANDOFF_V2.md`](HANDOFF_V2.md) (2026-11-13). It covers:
> - the ordered study of the owner's v2 reference material;
> - the v1-vs-reality audit;
> - the pitch;
> - twelve specified epics and the phased plan.
>
> This file remains the record of v1.

**Purpose of this file**: the persistent, single source of truth for "where StationOS actually stands," written so a new engineering session (human or AI) can continue without this conversation's history. If something here conflicts with a doc in `docs/`, the more detailed doc wins for *content*; this file wins for *current status and what to do next*.

Last updated: 2026-11-13 (v2 built — see §0 and HANDOFF_V2.md). Previously: 2026-11-09 (live station runtime shared by every page; twin v2 with associates, HV cage, DSP drivers and RTS; five specialist agents; Station Assistant chat; 15 new live pages. All ten roadmap milestones remain complete.)

---

## 0. Latest session (2026-12-02): v2.4 — PM shift, missing parcels, next-shift pack, report PDF

- **PM shift** (`pm_shift.py`, `PmShiftConfig`): one PM associate, a leader rota (night 2 supervisors + 1 manager, morning 1 + 1, PM 1 + 1; times proposed) and yard trucks.
  - Trucks: tomorrow's linehauls that come today (planned for this evening, or early with no pattern), the pallet truck (trailer swap) and the skip truck (compactor swap).
  - **GTDR in two phases** per truck: arriving outside → inside, leaving inside → outside. The associate does the phases, then the supervisor files the record. The checklist is generic, not a site SOP (Q32).
  - The associate's chores in priority order: GTDR, unload early trailers, re-open bag locations, refill bags, pallets, cardboard. Unfinished work becomes the handover.
  - Early trailers count as "already on the floor" in `known_ofd`. `next_day_config` places them at the station before shift start.
- **Missing parcels** (`dwell.py`): a parcel stow buffered in the hamper for 60+ min counts as missing only if the parcels that dropped in after it were already stowed. Otherwise it is backlog, not searched.
  - The bag locator ranks bags from the hamper cluster, using observable data only.
  - On the twin, the true bag is in the top 3 for ~88 % and the top 5 for ~99 % of cases, against ~34 bags per aisle. That is an upper bound (Q36).
  - `search_bags` is a floor action. The agents recommend it, and autopilot finds every slip.
  - Without a search, the parcel leaves in another route's bag (status `wrong_route`, a DEA miss, carried over).
  - FSAF is now caught by the bag scan (re-scan, right bag).
- **Final truckfile runs the plan at once** (`build_plan("final truckfile")`). The manager's 18:00 and 21:30 passes rebuild only if something changed.
  - **Next-shift pack** (`next_shift.py`): volume sources, trucks to come or already here, the three calculators run for tomorrow, plan / VET / VTO / rotation, leaders, the PM handover, and rule-based risks with mitigations. It has a PDF.
  - **Shift report PDF** (`report_pdf.py`): 12 sections in plain language. Every metric shows its target, met or missed, and what it means.
- API (`/pm-shift`, `/missing-parcels`, `/missing-parcels/{id}/search`, `/next-shift`, `/next-shift.pdf`, `/report.pdf`). New pages `/pm-shift`, `/missing-parcels`, `/next-shift`, plus a report PDF button. Assistant topics `missing_parcels`, `pm_shift`, `next_shift` (eval: 33 questions). Tests: `tests/simulation/test_v24_pm_dwell.py`, `e2e/v2_4.spec.ts`.
- **Benchmark** (seed 2, same harness as v2.3):

  | Scenario | DEA | OTD |
  |---|---|---|
  | normal | .997 → .997 | .912 → .962 |
  | ferry | .882 → .931 | .912 → .962 |
  | outage | .750 → .996 | .912 → .975 |
  | labour shortage | .993 → .997 | .912 → .962 |
  | peak | .695 → .992 | .912 → .975 |
  | dispatch | — | .700 → .924 |
  | pitch | .883 → .937 | .875 → .963 |

  - Missing parcels found on autopilot: every one in every scenario (observe finds none).
  - Peak stow WIP compliance under autopilot is volatile across seeds (.08 / .52 / .12 / .68 for seeds 2–5). Turning the v2.4 features off does not restore v2.3's .60, so treat it as noise in that metric, not a v2.4 effect. Worth a look.

## 0-prev. Session (2026-12-01): v2.3 — who does what, people, calculators, shift plan

- **Action policy** (`action_policy.py`, ADR-0009 amendment): every action is `auto`, `system` or `floor`.
  - Physical actions become **floor instructions** (`floor_tasks.py`, work item `floor_action`).
  - The record changes only when one is marked done on the floor. The effect is then checked after 15 min (seen / not seen).
  - On autopilot the simulated floor team does it after a per-action lag (0–6 min, `floor_lag`), and counterfactual plans schedule floor levers with the same lag.
- **Chat goals only recommend** (`loop.handle_goal(..., recommend=True)`). A standby driver from "protect OTD" is a recommendation too.
- **People.** `associates.py` gives synthetic previous-shift history, this shift by task, and status today (on floor / VET / VTO / absent).
  - Named moves (`move_associates.params.who`).
  - A new `swap_associates` lever (slowest loader ↔ a faster loader on shift, at least 12 % faster like for like).
- **Agents' own upkeep.** An hourly `refresh_truckfile` (auto). On autopilot only, the agents approve the drafted plan on the twin.
- **Tomorrow's plan** is a draft until approved (`approve_plan`, work item `plan_approval`).
  - Lean / balanced / safe options on the hourly labour plan, with a recommendation rule (proposed).
  - VET/VTO are only *recommended* by the plan. The close-out no longer posts them by itself.
  - Downloadable PDF (`plan_pdf.py`, new base dependency `reportlab`).
- **Calculators** (`calculators.py`): TPH & sortation HC, pick & stage HC, pick & stage progress per wave. The formulas were reproduced from the owner's sheets.
- **Assistant:** topics `who_does_what`, `tph` and `wave_progress`; the eval is now 30 questions × 3 days.
- Open questions Q27–Q31. Tests: `tests/simulation/test_v23_action_policy.py`.
- **Benchmark** (seed 2, observe → autopilot, agents every 15 sim min plus urgent wake-ups like the live session, floor levers with their lag):

  | Scenario | DEA | OTD |
  |---|---|---|
  | normal | .996 → .996 | .912 → .975 |
  | ferry | .881 → .932 | .912 → .975 |
  | outage | .750 → .996 | .912 → .975 |
  | labour shortage | .994 → .991 | .912 → .962 |
  | peak | .695 → .984 | .912 → .962 |
  | dispatch | — | .700 → .924 |
  | pitch | .883 → .931 | .875 → .963 |

  Stow WIP compliance on peak: .79 → .60 (v2.2 was .04).
  - A harness that steps only every 15 min *without* urgent wake-ups scores OTD ~.92: the cadence matters more than the floor lag.
  - A flat 8-min floor lag on every floor action double-counted walk time the twin already models and cost ~4 pp OTD. Hence `floor_lag` per kind.

## 0a. Previous session (2026-11-19): v2.2 — linehaul details & weather

- **Trip details like the owner's carrier tool** (`tracking.py`): per-stop arrival / dock / departure with A/M/Y source tags and early/late deltas; handling (live load, live unload, drop trailer, ferry check-in, disembark); load on board; trip details (contract, carrier, tender, transport plan, facility sequence, ferry booking, drivers, documents — synthetic). Trip alerts carry weather, sea state, the delay reason code and needed-by (induct end).
- **Ferry legs are realistic now:** disembark + drive from the arrival port is distance-based (`plan.PORT_ROAD_MINUTES`: 45 / 175 min), and the sailings moved earlier by the same amount, so every planned arrival — and the simulated day — is unchanged (only the sailing codes changed).
- **Unaccompanied ferry bookings** ship a detached trailer; a different tractor collects it at the arrival port. Cross-dock stops now dwell 40 min for a live load (`plan.CROSSDOCK_DWELL_MINUTES`; no new RNG draws, so the simulated day is unchanged).
- **Weather updates & forecast** (`weather.py`, `GET …/weather`): seeded moving systems; conditions at any point and time; station and facility hourly forecast; sea state and sailing risk on both crossings; a weather overlay on the maps with Now/+3h…+12h steps; weather along each trip's remaining route.
  - Information discipline: the forecast is public; delivery-weather disruptions appear only once observed; the ETA is never changed.
- **Agents:** `linehaul_weather_risk` (Inbound Agent, `prediction`) → watch the trip (recommendation in advise mode). **Assistant:** a new `weather` topic; the trip answer includes weather on the route. Eval: 27 questions × 3 days.
- Open questions Q23–Q26. Tests: `tests/simulation/test_v22_weather_linehaul.py`.

## 0b. Earlier session (2026-11-18): v2.1 — owner-described processes

The owner's new screenshots (gitignored `images_new/`) and floor notes led to these changes. See the ADR-0014 amendment and `docs/OPEN_QUESTIONS.md` Q15–Q22.

- **Swipe to finish is the departure.**
  - Physical leave is `left_at`; system departure (`departed_at`) is the swipe.
  - A route is late if it swipes after the end of its 20-minute wave.
  - An unswiped van wakes the agents, who send a reminder.
- **Timeline:** induct end 09:30, then sequencing (30 min), then pick & stage 10:00.
- **Breaks and fast start:** breaks 05:30–06:00 (unpaid) and 08:30–09:00 (paid); induct fast start is 7 minutes.
- **Flow-balance levers:** `induct_mix`, `pace_induct`, `pause_belt`.
- **Non-conveyables:** NC flexi belt, then the NC cage, then manual stow.
- **Floor layout:** zones A1–A26 and B1–B68, with aisles of two facing zones.
- **Stowers:** 2–3 aisles per stower, with per-aisle hampers.
- **Package sizes and sort-zone slots.**
- **Trip tracking:** `GET /runtime/sessions/{id}/trips[/{trip_id}]`, built from the announced ETA only.
- **New agent risks:** `induct_behind_stow`, `flow_balance_restored`, `stow_coverage_gap`, `induct_fast_start_missed`, `late_trailer_after_cut` (force induct while a late trailer unloads), and `pending_swipe` (redefined).
- **Assistant topics:** departures, flow balance, NC, aisles, fast start, sequencing, trip. The golden eval has 78 cases, 99/99 facts and 0 grounding violations.
- **Calibration (proposed):** automated line 1400 PPH, 12 stowers, 3 problem solvers.

Measured (seed 2, observe→autopilot; agents step every 15 min or when woken by an urgent event):

| Day | DEA | OTD | Stow WIP compl. | STF in wave |
|---|---|---|---|---|
| normal | .996→.997 | .912→.963 | .71→.67 | .91→.96 |
| ferry | .881→.933 | .912→.963 | .62→.65 | .91→.96 |
| line outage | .750→.997 | .912→.963 | .67→.75 | .91→.96 |
| labour shortage | .994→.993 | .912→.950 | .92→.79 | .91→.95 |
| peak | .695→.993 | .912→.975 | .79→.04 | .91→.97 |
| dispatch | .996→.996 | .700→.912 | .75→.75 | .70→.91 |
| pitch | .883→.932 | .875→.963 | .71→.54 | .88→.96 |

**Later the same day (owner decisions):**
- **Messages need no approval.** Driver and DSP messages (`notify_drivers`, `notify_swipe_finish`) now run without approval in every mode, including advise; they are applied with source `agent_autonomous` (ADR-0009 amendment). Everything else still waits for a supervisor.
- **No repeated recommendations.** In advise mode, a recommendation already waiting is not raised again each cycle, a new plan for a risk waits until the pending one is decided, and advisories repeat at most every 4 hours. On a pitch day with no approvals, waiting items drop from about 90 to 20.
- **Trip map on a real basemap.** OpenStreetMap tiles (Leaflet) of the Irish Sea, carrying fictional facilities: the station north of Dublin (not any real site's address), and ports on the Holyhead↔Dublin and Fishguard↔Rosslare crossings. The map is driven by the truckfile: today's trips plus tomorrow's from the close-out truckfile (`GET .../trips?day=today|tomorrow`), positioned by the delay the station knows. Ferry trips now start at their origin port.

**Known trade-off.** The agents buy DEA with extra induct capacity, which pushes Stow WIP above band; peak day is the extreme case (WIP compliance .04). The WIP-compliance weight is proposed (Q12), and the slow-loader and stop-belt candidates exist but the agents rarely choose them.

## 0c. Previous session (2026-11-13): StationOS v2 built

`HANDOFF_V2.md` was implemented end to end. ADRs:
- ADR-0014: fidelity, metrics, statuses;
- ADR-0015: work items;
- ADR-0016: labor plan, opportunities, rotation.

Summary:

**Metrics** (`metrics.py`, `SettingsConfig`):
- The owner's documented definitions are implemented exactly:
  - Stow WIP = INC ÷ Stow FPH × 60, with a 15/30 band;
  - compliance over 15-min intervals;
  - Induct FPH over a rolling 10 min, with a dynamic target from remaining volume ÷ remaining belt run time;
  - lost hours from belt gaps of 20–120 s;
  - downtime DPMO = stops ÷ inducted × 10⁶;
  - INC, dwell, pending re-induct, misdivert and network missorts.
- Every metric shows its provenance and inputs in an ⓘ drawer.
- Settings are editable live.

**Twin:**
- **Site-profile timeline:** trailers land on D-1 and wait in the yard; sort starts at 02:30 with breaks; pick starts at 10:00.
- **Physical model:**
  - an automated line with non-con diversion;
  - auto-divert fingers (full bay → jackpot);
  - a stow buffer of 10–24 min with a drain after pick start;
  - containers per trip and trip legs;
  - planned vs. unplanned volume.
- **Problem-solve flows:**
  - damaged packages go through manager approval;
  - misdivert → re-induct;
  - network missorts;
  - missed induct;
  - stower FSAF and spot checks.
- **Cycle actions:** force induct, change cycle, enable next cycle; without a change, wrong-cycle holds.
- **Runtime:**
  - unified work items with expiry and carry-over;
  - the `pitch_day` preset with chapter seek (forward on reflexes, backward by deterministic replay);
  - `scale`;
  - the shift report.

**Planning:**
- The labor plan has work groups and an hourly path grid.
- VET/VTO are opportunities with sign-up windows: associates submit, the station accepts.
- Rotation is a Hungarian assignment over trained and disallowed paths.

**Agents:**
- 14 new risks, with reflexes and planned candidates.
- WIP compliance is a scored term (`wip_compliance_pp` 0.02, proposed); score version `2026-11-13.1`.

**Assistant:**
- 11 new topics (`explain_v2.py`) and v2 actions.
- A golden eval of 60 cases: routing 20/20, fact recall 72/72, 0 grounding violations.

**UI** (13 new or rebuilt pages):
- Command Center tiles with drawers; the cycle banner; the work-item inbox and bell; Settings; Shift report; presenter chapters and scale.
- Receive (planned/unplanned, linehauls with group-by and trip drawer); Sort (status, induct areas, containers); Stow (clusters, fingers).
- Dwell/Ageing status trees with drill-downs; Plan vs. Actual.
- Shift Plan (next day / pre-shift, opportunities); Rotation; Associates by path.

**Measured** (seed 2, observe → autopilot, 2 belief futures; synthetic):

| Preset | DEA | OTD | Stow WIP compliance |
|---|---|---|---|
| Normal day | 98.8% → 99.9% | 96.3% → 96.3% | 78% → 81% |
| Ferry disruption | 87.3% → 94.0% | 96.3% → 96.3% | 59% → 39% |
| Induct line outage | 72.4% → 99.9% | 95.0% → 96.3% | 63% → 74% |
| Labor shortage | 98.5% → 99.7% | 92.5% → 96.3% | 59% → 48% |
| Peak volume | 66.9% → 97.8% | 93.8% → 96.3% | 81% → 63% |
| Dispatch disruption | 98.7% → 99.8% | 72.5% → 92.5% | 85% → 78% |
| Pitch day | 87.5% → 94.3% | 92.5% → 96.3% | 67% → 36% |

Honest trade-off: to save DEA the agents extend pick start and add induct capacity, which pushes Stow WIP out of its band on the hardest days. The WIP weight is proposed. Raise it if the site values WIP compliance over the last DEA points (Q12).

**Verified:**
- backend 335+ tests pass (`POSTGRES_PORT=5433`); ruff clean;
- frontend build and lint clean;
- Playwright: all specs pass (56, including the v2 shell and v2 pages specs), run serially. Parallel runs share the default session and flake.
- Screenshots checked: light, dark, and 390 px.

**Open:** Q1–Q14 in `docs/OPEN_QUESTIONS.md`. Nothing is committed yet. `V2/` is gitignored.

## 1. Current milestone status

| Milestone | Status |
|---|---|
| 1 — Software foundation | ✅ Complete |
| 2 — Domain model and event infrastructure (Cycle 1 slice) | ✅ Complete |
| 3 — Data engineering and analytics | ✅ Complete |
| 4 — Digital twin | ✅ Complete |
| 5 — Agentic AI system | ✅ Complete |
| 6 — Reinforcement-learning environment | ✅ Complete |
| 7 — Agent and RL coordination | ✅ Complete |
| 8 — Predictive intelligence | ✅ Complete |
| 9 — Governance and reliability | ✅ Complete |
| 10 — Operational command centre (Part 1: API, Part 2: frontend) | ✅ **Complete, both parts** |

**There is no "next milestone" queued.** `docs/ENGINEERING_ROADMAP.md`'s original ten-milestone sequence is fully delivered. §9 below discusses what a genuinely new phase of work could mean — don't assume one without asking.

## 1b. Latest session (2026-11-12, part 2): next day from the final truckfile, assistant as analysis + RAG + LLM

- **GTDR** = Global Trailer Dock and Release (confirmed by the owner); the labels are updated.
- **Removed pages:** Station Overview, Truckfile & Ferries and the Cycle-1 Live Twin. "/" now opens the Command Center, and the truckfile lives in Close-out & Tomorrow. Backend endpoints for the old pages (`/simulation/live`, `/inbound/truckfile`) are unchanged.
- **Next day from the final truckfile:**
  - `Closeout.next_day_config()` builds day N+1 from the final truckfile, today's carry-over (rollover, cluster transfer, re-attempts, late trailer) and the manager's plan (stowers, induct lines, problem solve, HV, pickers, routes).
  - Revisions not yet learned still happen and are revealed 90 min before the trip.
  - Exposed as `POST /runtime/sessions {source: "next_day"}`, the "Run day N+1" button and the session-bar option.
  - Days chain indefinitely.
- **Assistant (ADR-0013):** `explain.py` (DEA/OTD root cause with decisions and replay-without-decisions impact; trucks/ferries/truckfile/GTDR; labor and VET/VTO; tomorrow; decisions; shift) + `knowledge.py` (BM25 over a live corpus, cited sources) + a number-checked local-LLM summary + follow-up memory. Requests still coordinate the agents.
- **Verified:**
  - backend 300 passed;
  - frontend build and lint clean;
  - Playwright 38/38, including next day + assistant against the live LLM;
  - assistant page screenshot checked; 0 px overflow at 390px.
- **Known limit:** the 1.5B model's summaries can simplify or mislabel. They're labelled inferred, and numbers are guarded. `OLLAMA_MODEL=qwen2.5:7b` would read better.

## 1a. Previous session (2026-11-12): after-dispatch close-out, floor/yard exceptions, road map

The owner described what happens after dispatch (supervisor: GTDR, ferry checks / truckfile updates that are never truly final, in-station and on-road scrubs; manager: headcount, OFD volume, SPR, TPH → VET/VTO, which associates choose to accept, then the daily plan with aisle volume division and job rotation). They also asked for:
- wrong-staging-scan alerts that manage the neighbouring routes and tell DSPs/drivers;
- live staging and aisle floor plans;
- a more realistic driver map;
- VSA checks with grounded vans and their follow-up;
- the sweep, with cluster transfer of left-behind parcels.

Built:
- **Twin** (`model.py`):
  - per-route pre-drawn wrong staging scans (the route can't load until restaged; the neighbouring location is obstructed) and forgotten bags (flagged at staging);
  - the problem-solve sweep follows the pickers aisle by aisle: a found parcel is staged to the cart if the van hasn't left, otherwise it becomes a `cluster_transfer`;
  - yard-marshal VSA at check-in (finite marshals; minor defect fixed on site; grounded van → spare / borrowed / rental van, DSP default request after 20 min). VSA is folded into the 10-min launch-pad window (load 8 min);
  - notifications for supervisor, manager and DSPs;
  - `twin.urgent` wakes the agents immediately;
  - the day ends only when close-out completes.
- **Close-out** (`closeout.py`):
  - supervisor and manager task queues;
  - tomorrow's truckfile with ferry revisions learned only via checks, including after the final;
  - GTDRs (proposed fields);
  - scrubs;
  - VET/VTO offers with lead-time-dependent acceptance;
  - plan building (LPT aisle balancing, stow zones, rotation-aware assignment);
  - an end-of-day `evaluate()` readiness against the full truth.
- **Agents:**
  - new risks: `cart_misstaged`, `bag_left_in_aisle`, `van_grounded`, `vsa_queue` (floor/dispatch), and `truckfile_changed_since_plan`, `next_day_staffing_gap`, `ferry_check_due`, `gtdr_open` (new **Shift Planning Agent**);
  - reflexes for all of them;
  - belief futures pin observed VSA and floor outcomes.
- **Map** (`geo.py`): a generated city (grid, ring roads, radial highways, river with bridges); drivers move along shortest road paths; selected driver's path and stops; zoom.
- **UI:**
  - `/closeout`;
  - Stage → live floor plan; Pick → live aisle plan;
  - Dispatch → Yard · VSA and DSP comms tabs;
  - a notification bell with acknowledge;
  - new chat intents (`tomorrow`, `floor`, `yard` + actions).

Measured, seed 2 normal day (observe → autopilot): OTD 92.5% → 97.5%, DEA 99.3% → 99.8%. On a peak day (seed 5), tomorrow's staffing gap went from 5.8 (manager default schedule) to 0.8 (agent's early VET). The baseline OTD is no longer ~98% on calm days, because grounded vans and misstages now really cost departures.

Verified:
- backend 284 passed (with Postgres on 5433);
- frontend build and lint clean;
- Playwright 11/11 in `station.spec.ts`; all other specs passed in the full run;
- light, dark and 390px mobile screenshots checked (0 px horizontal overflow).

Open: GTDR form, VET/VTO acceptance, VSA/floor rates and the rotation rule are proposed (docs/OPEN_QUESTIONS.md).

## 2. Latest session (2026-11-09): live station runtime, multi-agent orchestration, Station Assistant

The owner asked for several things:
- every screenshot feature implemented;
- the Cycle-1 twin integrated into Station Overview;
- an Associates tab;
- agents that are adaptive rather than static (OTD was 96.3% in every scenario);
- every page live;
- a chatbot that can get agents to fix things ("fix stow WIP");
- elaborated outbound: route prioritisation, high value, and a DSP coordination window with late drivers, wave moves, swipe-to-finish and live locations.

Built (ADR-0012, feature map in `docs/STATION_PROCESS_MODEL.md`):
- **Twin v2** (`backend/app/simulation/station_ops/`): individual associates (role, skill, live task, rebalancing, VET with a 45-min lead time from a finite flex pool), problem solve, the high-value cage (two custody scans; staging waits on handoff), bay capacity → jackpot, picklists (priority, sideline), carts and staging, DSP drivers (per-DSP lateness, no-shows with DSP auto-standby, notifications, sector traffic, standby reassignment, swipe-to-finish), stop-level delivery attempts, RTS, an ageing backlog with scrubs, progressively revealed ferry ETAs, seeded daily friction, and injectable disruptions. There are 6 presets, including the new `dispatch_disruption`. All actions are replayable `Intervention`s.
- **Views** (`views.py`): one computed view per page, plus search.
- **Five specialist agents + orchestrator** (`backend/app/agents/station_ops/`):
  - reflexes (wave reminders, sector rerouting, standbys, prioritisation, swipe, HV reinforcement);
  - robust counterfactual planning over belief futures (no oracle; OTD scored vs. the original plan);
  - flex-pool arbitration;
  - a situation-conditioned playbook;
  - online capacity learning;
  - bounded decision latency.
- **Live runtime** (`backend/app/runtime/`): `StationSession` threads plus a session manager, and the `/runtime/*` API (state, control, actions, recommendations approve/dismiss, chat, search).
- **Station Assistant** (`runtime/chat.py`): deterministic intents first; the local LLM only classifies into the same closed intent set.
- **Frontend**:
  - shared 1 s live polling; session bar (clock, pause, speed, agent mode, new day); global cycle alert, search, and an assistant on every page;
  - new pages: Command Center (performance summary), Receive, Sort Overview, Stow & Buffers, Problem Solve, Package Summary (dwell, ageing, RTS, search), Outbound Overview (wave grid), Pick, Stage, Dispatch & DSPs (live map), High Value, Associates, Shift Plan, Station & Resources, Work Items, Agent Console, Assistant;
  - Station Overview now shows the live day plus a continuously replaying Cycle-1 hamper twin, above the analytics history.

Measured (seed 2, agents on autopilot, two belief futures):

| Scenario | DEA without agents | DEA with agents | OTD without agents | OTD with agents |
|---|---|---|---|---|
| Normal day | — | — | 98.8% | 100% |
| Induct line outage | 79.4% | 99.7% | — | — |
| Ferry disruption | 89.2% | 94.0% | — | — |
| Peak volume | 63.9% | 98.3% | 98.8% | 95.0% |
| Dispatch disruption | — | — | 73.8% | 91.2% |

OTD now varies by day and scenario; it is no longer a constant.

Honest trade-off: on peak days the agents extend pick start, buying +34 DEA points at the cost of timely-staged (100% → 80%) and OTD (98.8% → 95.0%). The score weights (proposed) decide that trade.

At high playback speeds, bounded decision latency makes the session pause while agents plan (the session bar shows "agents planning…"), so 60× is effectively slower on busy days.

Flaws found by running it, all fixed:
1. Agents acted hours late at fast playback, because wall-clock think time became simulated delay. Fixed by bounding decision latency.
2. Detectors used nameplate induct rates, so shortfalls were caught at 06:30 instead of 03:00. Fixed with online capacity learning.
3. A single absent stower collapsed DEA on unlucky seeds. Fixed with a labor-plan buffer.
4. The HV handoff with one associate bottlenecked staging. Fixed by staffing 2 HV associates.
5. The stow WIP band flagged healthy days. The band is now a proposed 0.5–10 min.
6. Reminder spam in the logs. Reminders are now batched.
7. Small mobile overflow. Fixed.

Verification: backend 269 tests; Playwright 40 tests (every route plus live flows: new day, chat acting, dispatch actions, pick prioritisation, scrub, copilot approval, truckfile → live day); screenshots in light, dark and phone layouts.

## 2a. Previous session (2026-11-08): Station Operations, the agentic loop, and the LLM fix

The project owner shared screenshots of real station command-centre tooling in `images/`. They asked for:
- the twin and the UI to be modelled on how such a station works;
- station metrics (DEA, sort compliance, OTD, ...);
- a daily truckfile updated from ferry status;
- an agentic system that learns situations and mitigates risks;
- a fix for the failing AI investigations.

**The screenshots are never committed.** They contain real employee logins and identifiers (hard rule 1), and `images/` is gitignored. Only generic process concepts were taken from them; see ADR-0011.

Built (ADR-0011):
- **Station Operations Twin** (`backend/app/simulation/station_ops/`): a full-day, package-level SimPy model covering the whole flow.
  - Flow: linehauls with ferry delays → doors/unload → induct lines (no-read/multi-read rework, outages) → sort (missorts, caught or left behind) → stow (WIP band) → cycle pick start, which blocks induct so late volume rolls over → pick → stage → depart (driver lateness) → delivery attempt (late routes run out of driver hours).
  - Five presets.
  - Mid-run levers: add stowers or pickers, open a spare induct line, extend pick start (capped at 45 min), prioritise late linehaul volume.
  - Deterministic per seed; ~0.2 s per simulated day.
  - Metrics, all `proposed`: DEA, OTD, sort compliance, timely staged, scan compliance, est. stow WIP compliance, induct FPH, stow PPH, lost hours.
- **Truckfile** (`backend/app/inbound/`, table `linehaul_trips`): daily creation plus ferry-status refresh through `FerryStatusProvider`. The only implementation is a seeded synthetic provider; there is no real-site scraping. Available in the UI, via the API, and as `scripts/refresh_truckfile.py` for cron.
- **Station Operations Agent** (`backend/app/agents/station_ops/`):
  - Sense: rule-based detectors (late linehaul → rollover, induct/stow capacity shortfall, line down, routes at risk of stage-by, WIP band, quality).
  - Simulate: counterfactual evaluation of candidate and compound plans (e.g. "+30 min pick start + 3 pickers").
  - Score: proposed weights.
  - Learn: playbook table `agent_playbook_entries`, conditioned on situation.
  - Act: `observe`, `advise`, or `autopilot` (applies to the twin only).
  - Persisted investigations send recommended plans to the approval queue as `station_ops_mitigation` decisions, with lever bounds in the policy engine, supervisor RBAC, and observed outcome re-run on fresh seeds.
- **Frontend**: Command Center (`/command`, with Overview, Inbound, Package summary, Outbound route grid and Agent decision log tabs), Inbound Truckfile (`/truckfile`), and Station Agent (`/agent`, executions, learned playbook, LLM status). Decision detail renders station-ops candidates and outcomes.

**The AI investigations "failure"** had two parts:
1. Ollama wasn't installed, so every run hit `Connection refused`.
2. The runner marked a run whose deterministic findings were complete as `failed`.

Fixes: Ollama installed with `qwen2.5:1.5b` (the new default, fits 8 GB RAM, short keep-alive). Such runs are now `degraded`; `failed` is reserved for evidence errors, and evidence errors no longer leave rows stuck in `running`. The Flow Intelligence Agent now completes against the real model (~9 s).

**Measured results** (seed 1, simulated):

| Scenario | DEA before | DEA with agent on autopilot |
|---|---|---|
| Induct line outage | 80.0% | 99.8% |
| Labor shortage | 70.9% | 99.8% |
| Peak volume | 69.2% | 99.5% |
| Ferry disruption | 88.0% | 93.7% |

Every run kept timely-staged at 100%. The ~730 packages still lost in the ferry disruption are on sailings that arrive after any allowed cutoff; the agent holds rather than over-extending.

**Flaws found by actually running it:**
1. Two concurrent line outages produced duplicate same-type risks, caught by the e2e console-error guard.
2. The playbook averaged lever scores across situations, so "extend pick start" scored after an extension was already applied made the agent stop extending early in later runs.

Both are fixed, with regression tests.

Verification:
- Backend: 233 tests.
- Playwright e2e: 21 tests, including the command-centre day, truckfile → simulate, and agent → approval → observed outcome.
- Screenshots checked in light, dark and phone layouts, with no horizontal overflow.

Run the stack with `ollama serve` (or `brew services start ollama`) alongside the backend and frontend.

## 2c. Previous session (2026-11-07): end-to-end live view and a flaw audit

The project owner ran the full stack and asked why they couldn't "see live changes" if the system mimics a station. They then asked for it to work end to end with enterprise-grade end-to-end metrics, and for a check of what wasn't working or wasn't implemented as planned.

**What "live" means here, honestly**: the operational views read the dbt analytics snapshot of the *synthetic* event log, which changes only when new synthetic events are ingested and the pipeline re-runs. Nothing about that was broken, but nothing in the UI showed a station *operating* either. The fix is a live **playback of the digital twin**, always badged "Simulated run" (ADR-0002/0006 unchanged).

Built:
- **`GET /simulation/live`** (SSE, `app/simulation/live.py`): steps the same SimPy model in sim-time increments and streams `LiveSnapshot` frames (funnel, stage WIP, utilization, hampers, cycle-time p50/p90 including true dock→stow, recent events). Bounded parameters, `MAX_FRAMES` cap, allow-listed scenarios, nothing persisted. Final counts are tested to equal `/simulation/run`.
- **`GET /analytics/end-to-end`**: the Cycle-1 funnel and per-stage cycle times from `curated_parcel_lifecycle`.
- **Frontend**: a new **Live Operations** view (`/live`); Station Overview gained the end-to-end funnel, stage cycle times and 15s auto-refresh with "updated Ns ago"; a new app shell (grouped nav, live backend-health indicator, theme toggle, responsive down to phone width); KPI, funnel, meter, hamper-grid and page-header components; a pixel-accurate `TimeSeriesChart`.
- **Permanent Playwright e2e suite** (`frontend/e2e/`, 15 tests, `npm run test:e2e`) against the running stack.

**Real flaws found and fixed** (each reproduced before fixing):
1. **Running `pytest` destroyed the dev database.** `tests/conftest.py`'s session teardown ran `drop_all` against the same database the app uses, so every app table vanished mid-session and the API returned 500s. The suite now uses an auto-created `<db>_test` database; verified that the dev event count is identical before and after a full run.
2. **`/health/ready` reported DuckDB "unreachable" whenever a dashboard loaded.** The probe opened DuckDB read-write while the analytics routes held read-only connections, and DuckDB refuses mixed-configuration connections in one process. This was reproduced 3 out of 3 times with concurrent requests and is now fixed with a read-only probe; the regression test fails without the fix.
3. **Agent fallback output was never persisted** (the long-standing open question). Fixed at the root in `mark_failed`; the API and frontend workarounds are removed.
4. **The live stream never terminated**: SimPy's own `run(until=...)` marker keeps `env.peek()` finite. Termination is now a domain condition (trucks done and no parcels in flight).
5. UI: filled buttons lost their label on hover (`.button:hover` outranked the modifier class); proposing a decision left the user hunting for it in the list (it now navigates to the new decision).

Environment note: `/tmp`-based virtualenvs get partly cleaned by macOS. The backend venv now lives at `backend/.venv` (gitignored).

## 2a. Milestone 10, Part 2 — the frontend (2026-10-31)

**`frontend/`** — a Vite + React 19 + TypeScript SPA (no SSR, no Node server of its own), per the scoping conversation's decision: React Router for the seven views, TanStack Query for server state, inline SVG charts (no charting library dependency). Design tokens (`src/index.css`) come from the `dataviz` skill's validated reference palette.

**Seven views**, each with a `DataSourceBadge` ("Synthetic data" / "Simulated run," never "live" — Milestone 10's exit criterion, satisfied literally):
- Station Overview, Induct & Sortation, Stow & Jackpot — read `/analytics/*`.
- AI Investigations (+ detail) — lists/runs the Flow Intelligence Agent, evidence categories shown with fixed-color badges, never flattened to prose.
- Digital Twin Scenario Runner — runs a shipped scenario, shows a real summary.
- RL Policy Comparison — evaluates the two baseline policies (never PPO) against a scenario, as small-multiple bar charts (never one dual-axis chart for metrics of different scale/unit).
- Decisions & Audit History (+ detail) — the full governance pipeline: propose, RBAC-checked approve/reject via the agreed **dev-mode role picker** (prominently labeled in the UI itself — not just in docs — as not real authentication), observe outcome, shadow mode (visibly distinct status, no approval form rendered for it at all).

**Four real bugs found and fixed by actually running the app in a browser** — this sandbox has no `chromium-cli`; Playwright with a downloaded Chromium was used instead (see `frontend/README.md`'s "Testing in a browser" section for the exact approach). None of these were visible from reading the code:
1. An SVG chart with a `viewBox` but no explicit CSS `height` rendered ~9x too tall (the browser fell back to the viewBox's own intrinsic aspect ratio to compute height from `width: 100%`).
2. SVG `<text>` inside a `preserveAspectRatio="none"`-stretched coordinate space rendered as distorted, illegible glyphs — axis labels were moved to plain HTML below the SVG.
3. Clicking into a just-run agent execution's detail page showed "no findings," even though real deterministic findings were computed — because (per Part 1's own documented finding) `AgentExecutor`'s LLM-fallback path never persists its output to the audit row, and the detail page's `GET` honestly reflected that. Fixed by seeding the React Query cache with the `/run` mutation's actual response, so the real result shows immediately after running, while a later page reload still honestly shows what's actually persisted.
4. The RL Policy Comparison view defaulted to the alphabetically-first scenario (`delayed_inbound_trucks`) rather than the `rl_`-tuned family — silently comparing policies on a scenario Milestone 6 already documented as never producing a meaningful difference between them.

*(At the time, no permanent frontend test suite was built. One now exists; see §2.)*

## 3. The scoping conversation's decisions, and how they played out

Recap from the prior session (`docs/ENGINEERING_ROADMAP.md` Milestone 10's write-up has the full detail): (1) API first, frontend second, in separate sessions — done, this session was the second one; (2) RBAC-gated actions reachable from the UI via a dev-mode role picker — built, see `src/components/RolePicker.tsx`; (3) a more-complete-than-minimal REST API — Part 1 already did this; (4) lightweight Vite + React + TypeScript SPA — done, no SSR framework, no heavier alternative considered once that was settled.

## 4. Known limitations

- **RBAC's limitation (Milestone 9) is unchanged and now surfaced in two places**: the API (`docs/API_REFERENCE.md`) and the UI itself (the role picker's own on-screen warning). Still no real login/session system — a role is claimed, not verified.
- **Cycle 2 has no UI, because it has no data.** High-value processing, Pick & Stage, dispatch waves, and returns were never built at any layer (domain model, events, analytics, or now frontend) — this isn't a frontend gap, it's upstream of the frontend entirely.
- **The e2e suite needs the stack running** and writes to the dev database (it proposes/approves a decision and runs the agent). It isn't wired into CI yet, because CI has no browser or frontend job.
- **Live Operations streams a simulated run, not operations.** There is still no live operational source; Station Overview moves only when the synthetic pipeline re-runs. A UI-triggered "ingest a new synthetic shift and rebuild analytics" action is a plausible next step, but it isn't built.
- **The decision-proposal form in the UI targets one specific scenario family** (`rl_stow_balancing.yaml`, three preset candidates matching `scripts/run_decision_demo.py`) — not a generic per-scenario candidate builder, since the API doesn't expose a scenario's aisle layout for the UI to build weights against generically. Documented in `frontend/src/views/DecisionHistory.tsx`'s own comment.

## 5. Open questions

Full register: `docs/OPEN_QUESTIONS.md`. New this session: should a permanent frontend test suite be built (leaning: yes, once the view set stabilizes); should `/rl/evaluate` ever expose a better-performing policy than the baselines (leaning: not yet, same reasoning as before). Reaffirmed: the `AgentExecutor` fallback-output-not-persisted gap now has two independent workarounds (API + frontend) rather than a root-cause fix — a real, if currently tolerable, smell worth revisiting if it recurs a third time.

## 6. Security considerations

The frontend adds no new backend trust boundary — it calls the exact same RBAC-checked, path-traversal-safe API Part 1 already built, with no parallel or weaker path. The dev-mode role picker is visibly, prominently labeled as not real authentication, in the UI a reviewer would actually see, not only in a doc they might not read. No real secrets, credentials, or data introduced. `.env.local` (the only place `VITE_API_BASE_URL` is actually set per-developer) is gitignored via Vite's own `*.local` pattern; only `.env.example` (placeholder values) is committed.

## 7. What a genuinely new phase of work could mean

The ten-milestone roadmap as originally scoped is done. Real, legitimate next steps exist, but none is "the next milestone" — picking one is a decision for whoever is directing the next session, not something to assume:

- **Wire the e2e suite into CI** (needs a frontend job with a browser, plus the seeded stack).
- **A UI-triggered synthetic ingest + analytics rebuild**, so the operational views can move on demand.
- **A second predictive candidate area** (Milestone 8's non-goal: five of six candidate areas were never attempted, two of which — route readiness, dispatch delay risk — still can't be, since they need Cycle 2 data).
- **Domain-randomized RL training** (Milestone 6's own open question — PPO's advantage vanished on a held-out scenario; training across varied seeds/parameters was never tried).
- **The rest of the agent roster** (`docs/AGENTIC_ARCHITECTURE.md` names Station Orchestrator, Planning, Investigation, Dispatch Intelligence, Reconciliation and Returns — only Flow Intelligence exists).
- **Cycle 2 itself** (Pick & Stage, dispatch, routes, waves, vans, returns) — the actual prerequisite for the Cycle-2-dependent predictive areas and frontend views that were skipped throughout, not a small addition.
- **A real risk/blast-radius model** beyond the Milestone 7 stub, and **real identity/auth** behind RBAC's claimed role — both explicitly flagged as stubs/gaps since Milestone 9, never silently left implicit.

## 8. Exact instructions for the next session

1. Read this file in full, then ask what's actually wanted — there's no default "next milestone" to fall back on anymore. §7 lists legitimate candidates, not a queue.
2. Confirm everything still works before changing anything: backend — `cd backend && pip install -e ".[dev,analytics,rl,predictive]" && ruff check .`; bring up Postgres, `alembic upgrade head` (four migrations), `pytest -q` (197 tests, against an auto-created `<db>_test` database). Frontend — `cd frontend && npm install && npm run build && npm run lint`, then with both servers up, `npm run test:e2e`. Then actually run both together (`uvicorn` + `npm run dev`) and click through at least one view for real — don't assume either side still works just because its own checks pass in isolation.
3. If frontend changes are in scope: read `frontend/README.md`'s two documented SVG gotchas before touching `src/components/charts/` — they're easy to reintroduce.
4. Whatever gets built next, follow the same discipline every milestone here did: verify for real (not "should work"), catch and honestly document real bugs rather than quietly working around them, update every relevant doc (not just this file), commit in small logical groups, and don't silently expand scope beyond what was actually asked for.
