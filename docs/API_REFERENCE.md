# API Reference

## Status: Milestone 10, Part 1 of 2 — the API layer (2026-10-31)

`docs/ENGINEERING_ROADMAP.md` Milestone 10 is "Layer 6, a usable React/TypeScript command centre." Before any frontend scoping conversation reached a decision, the project owner explicitly chose to sequence this milestone in two parts: **build the complete backend API layer first, then the frontend that consumes it, in a separate session.** This document covers Part 1. The React frontend (Part 2) has not been started — see `HANDOFF.md`.

Until Part 1, `backend/app/api/routes/` had exactly one file (`health.py`, `/health` and `/health/ready`). This document covers everything added for Part 1: five new routers, a new `backend/app/schemas/` package for HTTP-facing request/response models (populated for the first time — `docs/SYSTEM_ARCHITECTURE.md` always said this would happen "once API-facing schemas are needed"), and CORS configuration for a local Vite dev server.

## Scope: which views get an API, and which don't

Per the scoping conversation, only the views with real data behind them get endpoints:

| View (Milestone 10 list) | API support |
|---|---|
| Station overview, induct/sortation, stow/jackpot | `/analytics/*` (Milestone 3's dbt metrics) |
| AI investigations | `/agents/flow-intelligence/*` (Milestone 5) |
| Digital-twin scenario runner | `/simulation/*` (Milestone 4) |
| RL policy comparison | `/rl/*` (Milestone 6) |
| Decision and audit history | `/decisions/*` (Milestones 7 & 9) |
| High-value processing, Pick & Stage, dispatch waves, returns | **Not built** — Cycle 2 doesn't exist (no domain model, no events); there is nothing for an endpoint to read |

## Security boundaries specific to exposing this over HTTP

Two things that were fine for a trusted local CLI script become real risks once reachable over the network, and are handled deliberately, not by accident:

1. **No arbitrary filesystem path from an HTTP caller.** `scripts/run_simulation.py`/`scripts/train_rl_policy.py` accept a free-form `--scenario` path because invoking them is a trusted local action. `POST /simulation/run`, `POST /rl/evaluate`, `POST /decisions`, and `POST /decisions/{id}/observe-outcome` instead take a `scenario` **filename**, resolved only against the shipped-scenarios directory by `app/simulation/config.py::resolve_shipped_scenario_path` — which calls `Path(filename).name` before the lookup, stripping any directory-traversal attempt, so `"../../../../etc/passwd"` resolves to looking for a file literally named `passwd` *inside* the scenarios directory (and fails to find it), never reading the real file. Verified with a dedicated test (`tests/simulation/test_config.py`, `tests/api/test_simulation.py`).
2. **No arbitrary DuckDB path from an HTTP caller either.** Every `/analytics/*` endpoint and `POST /agents/flow-intelligence/run` always reads the server-configured DuckDB file (`app/db/duckdb.py::resolve_duckdb_path`) — there is no `duckdb_path` field anywhere in `app/schemas/`. Even a read-only DuckDB connection to a caller-supplied path is an unnecessary arbitrary-file-access surface on a network-reachable endpoint; the CLI equivalents keep their explicit-path flexibility since they're trusted local invocations, not HTTP endpoints.
3. **CORS is a narrow, explicit allow-list** (`Settings.cors_allowed_origins`, default `http://localhost:5173`), not a wildcard — this is a local-first, single-operator tool, not a public multi-tenant service.

## Endpoints

### `/analytics` — read-only, Milestone 3 metrics

| Method | Path | Notes |
|---|---|---|
| GET | `/analytics/jackpot-volume` | |
| GET | `/analytics/wips` | |
| GET | `/analytics/induct-throughput` | |
| GET | `/analytics/stow-throughput` | |
| GET | `/analytics/parcel-dwell-time` | |
| GET | `/analytics/end-to-end` | Cycle-1 funnel (inducted / exception / sorted / ever-jackpotted / stowed) plus count, avg, p50, p90 for induct→sort, sort→stow and induct→stow, from `curated_parcel_lifecycle`. Status: `proposed`. |

All six return **503** if the dbt pipeline hasn't been run against the configured DuckDB file yet (a clean, documented state for a frontend to render "not built yet," not a raw 500).

### `/agents/flow-intelligence` — the AI investigations view

| Method | Path | Notes |
|---|---|---|
| GET | `/agents/flow-intelligence/executions` | List, most recent first |
| GET | `/agents/flow-intelligence/executions/{id}` | 404 if unknown |
| POST | `/agents/flow-intelligence/run` | Runs the real agent with `OllamaProvider` — never `FakeLLMProvider`, which is test-only. If Ollama isn't reachable, `AgentExecutor`'s existing, already-tested fallback returns deterministic findings with `interpretation_error` set — this endpoint adds no new failure-handling logic. |

**Fallback output is persisted** (fixed 2026-11-07): when the LLM step falls back, `AgentExecutor` marks the execution `FAILED`, records `error`, *and* stores the deterministic fallback output on the row (`repository.mark_failed(..., fallback_output=...)`). `GET .../executions/{id}` therefore returns the same findings `POST .../run` did, including after a reload. Before this fix the output was dropped, and both this route and the frontend carried workarounds; both are removed.

### `/simulation` — the digital-twin scenario runner view

| Method | Path | Notes |
|---|---|---|
| GET | `/simulation/scenarios` | Lists shipped scenario files (name, description) |
| POST | `/simulation/run` | Body: `{"scenario": "<filename>", "seed": <optional override>}`. Runs synchronously, returns a summary (event count, per-event-type counts, `source_kind: "simulated"`) — never the raw event list, and never writes to disk (unlike `scripts/run_simulation.py`'s Parquet export; an HTTP endpoint shouldn't have an uncontrolled file-write side effect). |

| GET | `/simulation/live?scenario=<filename>&seed=&step_seconds=30&frame_interval_ms=200` | **Server-Sent Events** stream of `LiveSnapshot` frames (`event: snapshot`), then `event: end`. Each frame: simulated clock, cumulative funnel counts, current WIP per stage, induct/stower utilization, per-aisle hamper levels, cycle-time stats (dock→stow, induct→sort, sort→stow, induct→stow) and the events emitted since the previous frame. Same shipped-scenario allow-list as `/run` (404 on unknown or traversal input). `step_seconds` is bounded to 5–600 and `frame_interval_ms` to 0–2000 (422 otherwise), and the stream is capped at `MAX_FRAMES` (2000), so it always terminates. Nothing is persisted, and every frame carries `source_kind: "simulated"`. Final counts match `/run` for the same scenario and seed (tested). |

### `/rl` — the RL policy-comparison view

| Method | Path | Notes |
|---|---|---|
| POST | `/rl/evaluate` | Body: `{"scenario": ..., "seeds": [...], "policies": [...]}`. Only `"static_baseline"`/`"rule_based_baseline"` are valid policy names (422 otherwise) — the trained PPO policy is deliberately not exposed here; there's no safe, generic way to accept an arbitrary model file path from an HTTP caller, and Milestone 6/7's own honest finding is that PPO isn't demonstrably better anyway. |

### `/decisions` — the decision/audit history view, and the one place the frontend can drive the governance pipeline

| Method | Path | Notes |
|---|---|---|
| GET | `/decisions` | Optional `?status=` filter |
| GET | `/decisions/{id}` | 404 if unknown |
| POST | `/decisions` | Proposes a decision — see `app/schemas/decisions.py::ProposeDecisionRequest` |
| POST | `/decisions/{id}/approve` | Body includes `approver_role` (`operator`/`supervisor`/`admin`) — **403** if that role isn't permitted for the decision's type (`app/security/rbac.py`), **409** if the record isn't `pending_approval` (already decided, or a shadow-mode record — see below) |
| POST | `/decisions/{id}/reject` | Same RBAC/state checks as approve |
| POST | `/decisions/{id}/observe-outcome` | **409** unless the record is `approved` |

`ProposeDecisionRequest.shadow: bool` (default `False`) proposes a decision that can never be approved, rejected, or have an outcome recorded — created with status `shadow` instead of `pending_approval`. No new check was needed for this: `approve_decision`/`reject_decision`/`observe_outcome` already only accept records starting from `pending_approval`/`approved` respectively, so `shadow` records are excluded automatically by the same existing guards.

**RBAC's honest limitation applies here too**: `approver_role` is a role the HTTP caller *claims*, checked against a fixed table — there is no login/session system behind it yet. A future, real auth layer would supply the verified role; the API doesn't pretend to have one now.

### `/station-ops`, `/inbound`, `/agents/station-ops`, `/llm` — Station Operations (2026-11-08, ADR-0011)

- `GET /station-ops/presets` — the fixed allow-list of scenario presets (`normal_day`, `ferry_disruption`, `induct_line_outage`, `labor_shortage`, `peak_volume`). An unknown name gets a 404 and is never treated as a path.
- `GET /station-ops/metric-definitions` — every metric's formula and `proposed` status, plus the agent's score weights and lever limits.
- `POST /station-ops/run-day` `{preset, seed, source: preset|truckfile, ofd_date?, interventions[]}` — a one-shot what-if run of the full day. Interventions are checked against the policy engine's lever bounds (422 if out of bounds).
- `GET /station-ops/live?preset&seed&mode=observe|advise|autopilot&source&ofd_date&learn&step_minutes&frame_interval_ms` — an SSE stream.
  - Emits `event: frame` `{snapshot, agent: {risks, new_actions}}` until every route has departed, then `event: end`.
  - Bounded by `MAX_FRAMES`.
  - `autopilot` applies plans to the in-memory twin only. With `learn=true`, evaluations are written to the playbook.
- `GET /inbound/truckfile?ofd_date` and `POST /inbound/truckfile/refresh` `{ofd_date, weather?, seed}` — the daily job: create the day's synthetic truckfile if missing, check every ferry sailing, and write revised ETAs. It is also available as `scripts/refresh_truckfile.py`.
- `POST /agents/station-ops/run` `{preset, seed, source, ofd_date?, until_minute, propose_decisions}` — a persisted Station Operations Agent investigation.
  - Records the agent's evaluations to the playbook.
  - Creates one `station_ops_mitigation` decision (`pending_approval`) per recommended plan.
  - Returns `{execution, decision_ids}`. The execution status is `completed`, or `degraded` if the LLM was unavailable; deterministic output is complete either way.
- `GET /agents/station-ops/executions[/{id}]` and `GET /agents/station-ops/playbook` (learned per-situation lever statistics).
- `GET /llm/status` — whether the configured Ollama model is reachable.
- `POST /decisions/{id}/observe-outcome` — `scenario` is now optional. It is ignored for `station_ops_mitigation`, which re-runs the twin with the approved plan on fresh seeds (`kind: simulated_rerun_on_fresh_seeds`).

### `/runtime` — live station runtime (2026-11-09, ADR-0012)

- `GET /runtime/sessions` and `POST /runtime/sessions` `{preset, seed?, mode, speed, source: preset|truckfile, ofd_date?}` — start a live simulated day. The new session becomes the default; with no seed, a fresh random day is drawn.
- `GET /runtime/sessions/{id|default}/state` — the snapshot, every page view, and agent risks, actions and pending recommendations.
- `POST /runtime/sessions/{id}/control` `{paused?, speed?, mode?: observe|advise|autopilot}`.
- `POST /runtime/sessions/{id}/actions` — an `Intervention` applied to the *simulated* station.
  - Bounded by `LEVER_LIMITS` (422 if outside); `inject_disruption` kinds and magnitudes are capped.
  - Actions include `add_stowers` / `add_pickers` (VET), `move_associates`, `open_induct_line`, `extend_cutoff`, `prioritize_route`, `sideline_route`, `unsideline_route`, `move_route_wave`, `notify_drivers` (route, late, all, `params.routes`, or `params.sector` + `leave_early_minutes`), `reassign_standby`, `notify_swipe_finish`, `resequence_unload`, `priority_late_linehauls`, and `start_scrub`.
- `POST /runtime/sessions/{id}/recommendations/{action_id}/approve|dismiss` — copilot approvals (409 if not pending).
- `POST /runtime/sessions/{id}/chat` `{message}` → `{reply, intent, actions, data, understood_by}`; `GET .../chat` returns the history.
- `GET /runtime/sessions/{id}/search?q=` — a package, container (route) or associate.
- `POST /runtime/sessions` with `{source: "next_day", mode, speed}` continues from the default session's close-out. Tomorrow is simulated from its final truckfile (revisions not yet learned still happen, revealed the next morning), carry-over and plan; 409 before the final truckfile is published. Session info carries `day`, `truckfile_version` and `next_day_ready`.
- Chat replies (`POST .../chat`) carry `title`, `sections` (computed lines), `sources` (`{kind, title, clock}`), `llm_summary` (number-checked, `inferred`) and `llm_status` (`grounded | withheld | unavailable | skipped`). See ADR-0013.
- `GET /runtime/sessions/{id}/map` — static geometry of the fictional delivery area (street grid, ring roads, radial highways, river and bridges, parks, neighbourhoods, route zones). Fetched once by the driver map.
- `GET /runtime/sessions/{id}/drivers/{driver_id}/path` — that driver's road paths (home → station, station → zone, stop tour, return) and stops done; 404 if unknown.
- `POST /runtime/sessions/{id}/notifications/{nid}/ack` and `POST .../notifications/ack-all` `{audience: supervisor|manager|dsp|all}` — acknowledge supervisor/manager/DSP notifications.
- The state's `views` also carry `yard` (VSA), `staging_floor`, `aisle_plan`, `notifications` and `closeout`. New action kinds (bounded by `LEVER_LIMITS`): `restage_cart`, `direct_sweep`, `request_replacement_van`, `add_yard_marshal`, `check_ferry`, `draft_gtdr`, `replan_next_day`, `offer_vet` (≤12), `offer_vto` (≤12).

### `/runtime` v2 additions (2026-11-13, ADR-0014/0015/0016)

- `POST /runtime/sessions` accepts `scale` (0.5–3.0; volume, routes and labour scale together) and the `pitch_day` preset. Session info carries `scale` and `pitch`.
- The state's `views` add the following (typed in `frontend/src/api/runtimeV2.ts`):
  - **Inbound and sort:**
    - `receive_v2`: per-cycle predicted dispatch, container-planned volume, a planned/unplanned status ladder, and linehauls with legs, issues, watch, group-by splits and containers;
    - `induct_v2`: overall status by cycle, induct areas (automated/manual lines) and containers per linehaul;
    - `stow_v2`: the stow breakdown per cluster and auto-divert fingers.
  - **Package status:**
    - `dwell_v2`: the canonical status tree by cycle and by delivery window;
    - `ageing_v2`: forward/reverse leg, missing/lost reviews and scrubs.
  - **Planning and people:**
    - `plan_vs_actual`: 15-minute intervals, automation vs. manual, labour by group;
    - `associate_performance`: induct/stow/pick by path, with the governance note;
    - `shift_plan_v2`: pre-shift and next-day plans, VET/VTO opportunities, and the rotation.
  - **Station controls and reference:**
    - `cycles`: banner, cycle table and cycle actions;
    - `settings`: values, editable keys, provenance and site profile;
    - `work_items_v2`: summary and items, including `REC-<id>` agent recommendations;
    - `metric_specs`: label, provenance, formula and unit;
    - `chapters`: demo bookmarks.
- Snapshot metrics carry `inputs` (the values in the calculation) and `target_max` (the upper Stow WIP threshold). New metric keys:
  - `stow_wip_minutes`, `stow_fph`, `belt_run_time`, `total_volume`, `inc`;
  - `missed_induct`, `induct_dwell`, `tasks_for_psa`, `pending_reinduct`;
  - `misdivert_dpmo`, `network_missorts`, `fsaf_dpmo`, `spot_check_dpmo`, `quality`.
  
  `GET /station-ops/metric-definitions` reports `documented | observed | proposed`.
- `POST /runtime/sessions/{id}/seek` `{minute}` jumps to a minute:
  - forward runs with agents on reflexes only;
  - backward replays the config plus every action taken before that minute.
- `PATCH /runtime/sessions/{id}/settings` `{stow_wip_lower_min?, stow_wip_upper_min?, stow_wip_compliance_target?, induct_dwell_minutes?}` returns 422 if the values are invalid or the field is not editable.
- `POST /runtime/sessions/{id}/work-items/{item_id}/complete|dismiss`. A `REC-<id>` item approves or dismisses that agent recommendation.
- `GET /runtime/sessions/{id}/packages?group=&status=&column=&by=cycle|window` lists every package behind a status-tree count (`count == len(items)`).
- `GET /runtime/sessions/{id}/trips?day=today|tomorrow|all` returns `{day, trips, map}` (v2.1). `trips` lists the truckfile's linehauls with status, lat/lon position, leg paths, ETA and known delay. `map` holds the fictional facilities, the basemap tile URL and the attribution.
- `GET /runtime/sessions/{id}/trips/{trip_id}` returns one trip's tracking view: legs, stops, timeline and a synthetic map, laid out from the *announced* ETA only. Returns 404 for an unknown trip.
  - v2.2: each trip (overview and detail) also carries `alerts` (weather, sea state, delay with a reason code, cancelled, needed-by), `next_stops`, `distance_km`, `duration`, `needed_by` (induct end, proposed), `detached_trailer` and `weather_risk` (a `prediction`, `proposed` heuristic). The detail adds per-stop `arrival` / `departure` (actual or ETA, source tag A/M/Y, early/late delta), `handling`, `dock`, `tractor`/`trailer`, `load` (packages, kg, m³) and `weather` at the stop; plus `details` (contract, carrier, tender status, operator type, transport plan, facility sequence, ferry booking, drivers, manifest, documents — all synthetic) and `weather` (`risk`, `worst`, `alerts`).
- `GET /runtime/sessions/{id}/weather?hours=3..24` (v2.2, default 12) returns the synthetic weather updates & forecast: `station` and `places[]` (now + hourly), `crossings[]` (sea state, wave height and sailing risk every 3 h, next sailings), `steps[]` (weather systems on the map now and every 3 h ahead), `warnings[]`, the proposed `thresholds` and a `note`. Not a live forecast.
- New v2.1 levers on `POST /runtime/sessions/{id}/actions`: `induct_mix` (target `smalls`|`regular`), `pace_induct` (`slow`|`normal`) and `pause_belt` (target line, amount minutes ≤ 30). `notify_swipe_finish` now reminds drivers whose van left without a swipe to finish (target route optional).
- `GET /runtime/sessions/{id}/report` returns the shift report (metrics, DEA/OTD analyses with replay impact, cycle actions, work items, tomorrow). It is flagged `simulated: true`.
- `GET /runtime/sessions/{id}/search?q=` handles bulk package IDs (space/comma separated), container IDs (`GAYLORD_…`, `PALLET_…`, with timeline) and associate activity timelines.
- **New action kinds** (bounded by `LEVER_LIMITS`):
  - `force_induct` (≤30 min), `change_cycle`, `enable_cycle` (≤8 h);
  - `rebalance_finger`, `approve_damaged`, `watch_trip`;
  - `post_opportunity` (≤12 HC, `target` VET|VTO, `params.frame`), `close_window`, `rerun_rotation`.

### `/runtime` v2.3 additions (2026-12-01, ADR-0009 amendment): who does what

- `GET /runtime/action-policy` lists every action kind with `class` (`auto` | `system` | `floor`), the owning `system`, a plain `label`, `needs_approval`, the physical `steps` (floor) and the `verify` check (metric, direction).
- **Floor actions wait for the floor.** `POST /runtime/sessions/{id}/actions` with a floor kind (e.g. `induct_mix`, `move_associates`, `swap_associates`, `pause_belt`) does **not** change the record. It returns `{…, "floor": true, "effect": "floor instruction FL-00n issued: …"}` and opens a work item of kind `floor_action`.
  - `POST /runtime/sessions/{id}/floor-tasks/{FL-n}/done` marks it done on the floor and applies it. Completing the `floor_action` work item does the same. Returns 409 if it is not open.
  - Approving an agent recommendation (`/recommendations/{id}/approve`) applies its system/auto part and issues floor instructions for the rest. The action's status becomes `on_floor` (with `floor_tasks: [FL-…]`) until they are all done, then `applied`.
- State `views.floor_tasks` = `{items[], summary{to_do, done, expired, effect_seen, effect_not_seen}, sla_minutes, verify_after_minutes}`. Each item has a `verify` block: `{metric, before, after, check_clock, result: waiting|seen|not_seen}`.
- Agent actions add `from_chat` (chat goals are always pending recommendations) and `floor_tasks`.
- **New action kinds:**
  - `swap_associates` (floor, `params.out`/`params.in` logins);
  - `refresh_truckfile` (auto, hourly by the agents);
  - `approve_plan` (system).
- **Associates:**
  - `GET /runtime/sessions/{id}/associates` returns `{rows[], status_counts, station_avg_uph, tasks, governance}`. Each row has its status today (`on_floor|off_shift|vet|vto|absent`), this shift by task (hours, units, UPH), history by task and its ratio to that history.
  - `GET …/associates/{login}` returns their previous shifts. History is synthetic and display-only.
- **Calculators** (pure, validated with 422):
  - `POST /runtime/calculators/tph`, `/pick-headcount`, `/pick-progress`;
  - `GET /runtime/sessions/{id}/calculators` returns defaults pre-filled from the live day, including per-wave progress.
- **Shift plan:**
  - `GET /runtime/sessions/{id}/shift-plan` returns `{tomorrow, truckfile_version, truckfile_refreshes, plan, history, pdf_ready}`. The plan carries `status` (`draft` | `approved`), `options` (lean/balanced/safe, `recommended`, `why`) and `offers_recommended`.
  - `POST …/shift-plan/approve` returns 409 if the plan is already approved or there is none.
  - `GET …/shift-plan.pdf` downloads the PDF (`reportlab`). Returns 409 before the evening plan exists.

### `/runtime` v2.4 additions (2026-12-02): PM shift, missing parcels, next-shift pack, report PDF

| Method | Path | What |
|---|---|---|
| GET | `/runtime/sessions/{id}/pm-shift` | Leaders on site and the rota, the PM associate (task, duties, utilisation), yard trucks with their GTDR records (two phases each, checklist, done time and by whom), chores, compactor / pallet trailer, handover |
| GET | `/runtime/sessions/{id}/missing-parcels` | Stow-buffered dwell by aisle, missing parcels (60+ min stow buffered) with the bag locator (candidates, probability, cumulative, `bags_to_80` vs `bags_in_aisle`) and recommended bags |
| POST | `/runtime/sessions/{id}/missing-parcels/{MP-n}/search` | Body `{"bags": [...]}` (≤ 12, `^[A-Z0-9/-]{1,16}$`; empty = recommended; `HAMPER` = hamper/floor). Issues a **floor instruction** (`search_bags`); the record changes when it is done on the floor. 404 unknown, 409 already resolved |
| GET | `/runtime/sessions/{id}/next-shift` | The next-shift pack: volume sources, trucks to come / already here, plan, VET/VTO, rotation, the three calculators run for tomorrow, leaders, PM handover, risks with mitigations |
| GET | `/runtime/sessions/{id}/next-shift.pdf` | The pack as a PDF (attachment); 409 before the final truckfile's plan exists |
| GET | `/runtime/sessions/{id}/report.pdf` | The detailed shift report as a PDF (attachment) |

`GET /report` also returns `missing_parcels` (summary) and `pm_shift` (`trucks`, `handover`). The final truckfile now builds tomorrow's plan straight away (a draft until approved); the manager's 18:00 build and 21:30 review rebuild it only if something changed.

## Interactive docs

FastAPI auto-generates `/docs` (Swagger UI) and `/redoc` from the route/schema definitions above — run the server (`uvicorn app.main:app --reload`, or `docker compose up`) and open `http://localhost:8010/docs` (or `:8000` without the Docker port remap) to try any endpoint directly.

## A bonus found while building this: automatic HTTP span instrumentation

FastAPI 0.162 ships its own built-in OpenTelemetry integration (`fastapi/telemetry/`) — once `app/core/tracing.py::configure_tracing()` sets a real `TracerProvider` (which `app/main.py` does at import time), every HTTP request automatically gets a `SERVER`-kind span with standard semantic-convention attributes (`http.route`, `http.response.status_code`, etc.), with no extra instrumentation package installed or code written for it. This is in addition to, not instead of, the explicit spans `app/orchestration/runner.py` and `app/security/decision_service.py` already add around their own multi-step operations.
