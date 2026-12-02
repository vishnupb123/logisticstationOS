// StationOS v2 runtime contract (HANDOFF_V2): the extra page views the backend
// adds to /runtime/sessions/{id}/state (`views.*`) and the v2 endpoints.
// Types mirror backend/app/simulation/station_ops/views_v2.py, status.py,
// metrics.py and app/runtime/session.py. Synthetic data only.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "./client";
import type { FloorTasksView } from "./v23";

const SID = "default";

export type Provenance = "documented" | "observed" | "proposed";

export interface MetricSpec {
  label: string;
  status: Provenance;
  formula: string;
  unit: string;
}

/** Inputs exposed by the metric engine for the "How this is calculated" drawer. */
export type MetricInputs = Record<string, unknown>;

// --- receive -----------------------------------------------------------------------
export interface StatusLadder {
  manifested: number;
  in_transit: number;
  arrived: number;
  marked_for_reprocess: number;
  inducted: number;
  stow_buffered: number;
  stowed: number;
  sidelined: number;
}
export interface ReceiveCycle {
  predicted_dispatch: number;
  current_cycle_planned: number;
  current_cycle_arrived: number;
  other_unplanned_arrived: number;
  total_arrived: number;
  planned: StatusLadder;
  unplanned: StatusLadder;
}
export interface TripLeg {
  from: string;
  to: string;
  mode: "road" | "ferry";
  planned_depart: number;
  planned_arrive: number;
  planned_depart_clock: string;
  planned_arrive_clock: string;
  eta_clock: string;
  state: "done" | "active" | "planned";
}
export interface ContainerRow {
  id: string;
  type: "GAYLORD" | "PALLET";
  pending_induct: number;
  total: number;
  unloaded?: boolean;
  clusters?: Record<string, number>;
}
export type GroupByKey = "none" | "package_size" | "destination" | "station_ead" | "cycle" | "cluster";
export interface LinehaulV2 {
  trip_id: string;
  origin: string;
  status: "In Yard" | "Arrived" | "Pending Depart" | "In-Transit" | "Cancelled";
  location: string | null;
  planned: string;
  planned_minute: number;
  eta: string;
  actual: string | null;
  volume: number | null;
  unload_sequence: number | null;
  via_ferry: boolean;
  operator_type: "single" | "team";
  tractor: string | null;
  trailer: string | null;
  legs: TripLeg[];
  issues: { kind: string; detail?: string; text?: string; revisions?: number }[];
  watched: boolean;
  group: Record<Exclude<GroupByKey, "none">, Record<string, number>>;
  containers: ContainerRow[];
  unplanned_share: number;
}
export interface ReceiveV2 {
  cycles: Record<"CYCLE_1" | "High_Value", ReceiveCycle>;
  linehauls: LinehaulV2[];
  watch: string[];
  group_by: GroupByKey[];
}

// --- induct / stow -------------------------------------------------------------------
export interface InductOverall {
  current_cycle_planned: number;
  current_cycle_inducted: number;
  other_unplanned_inducted: number;
  total_inducted: number;
  manifested: number;
  arrived: number;
  marked_for_reprocess: number;
  inducted: number;
  stow_buffered: number;
  stowed: number;
  sidelined: number;
}
export interface FastStartLine {
  line: string;
  first_scan: string | null;
  minutes_after_start: number | null;
  status: "met" | "missed" | "pending" | string;
}
export interface InductArea {
  line: string;
  /** Line number the backend levers address (NC1 = 99). */
  line_index?: number;
  type: "Automated" | "Manual" | "NC (flexi belt)";
  status: "Running" | "Down" | "Unstaffed";
  down_reason: string | null;
  inductor: string | null;
  target_pph: number;
  benchmark_pph: number;
  actual_pph: number;
  /** actual / benchmark as a ratio (1 = 100%). */
  pct_of_benchmark: number | null;
  pph_last_hour: number;
  inducted: number;
  lost_hours: number;
  stops: number;
  downtime_dpmo: number;
  paused_minutes: number;
  fast_start: FastStartLine;
  no_read: number;
  multi_read: number;
  misapplied_label: number;
}
export type PackageSize = "EXTRA_SMALL" | "SMALL" | "MEDIUM" | "LARGE" | "HEAVY_BULKY_NON_CON";
export interface FlowAction {
  minute: number;
  clock: string;
  action: "smalls_first" | "regular_mix" | "slow_loaders" | "normal_pace" | "pause_belt" | string;
  detail: string;
  wip: number;
}
/** Induct ↔ stow flow balance (owner-described levers). */
export interface FlowBalance {
  induct_fph: number;
  stow_fph: number;
  stow_wip: number;
  /** Stow WIP band [lower, upper] in minutes. */
  band: [number, number];
  mix: "regular" | "smalls";
  /** Loader pace multiplier (1 = normal, <1 = slowed). */
  pace: number;
  queue_by_size: Partial<Record<PackageSize, number>>;
  smalls_waiting: number;
  actions: FlowAction[];
}
export interface InductFastStart {
  window_minutes: number;
  met: number;
  lines: number;
  value: number | null;
  by_line: FastStartLine[];
}
export interface InductV2 {
  overall: Record<"CYCLE_1" | "High_Value" | "Unplanned", InductOverall>;
  areas: InductArea[];
  flow: FlowBalance;
  fast_start: InductFastStart;
  containers: { linehaul: string; containers: ContainerRow[] }[];
  noncon_queue: number;
  noncon_total: number;
}
export interface StowCluster {
  cluster: string;
  planned: number;
  arrived: number;
  inducted: number;
  stow_buffered: number;
  stowed: number;
  stow_plan: number | null;
  ps: number;
  jackpot_buffered: number;
  unopened_bags: number;
  minutes_of_work: number | null;
  stow_rate: number;
  scan_compliance: number;
  active_stowers: number;
}
export interface Finger {
  machine: string;
  status: "Active" | "Down";
  clusters: string[];
  rebalanced_to: string | null;
  buffer: number;
  bay_capacity: number;
  full_bay: boolean;
  full_bay_events: number;
  jackpot_rate: number | null;
  no_read_rate: number | null;
  current_volume: number;
  volume: number;
  pct_station_volume: number;
  avg_pph: number;
}
/** One aisle: two facing sort zones sharing one hamper. */
export interface StowAisle {
  aisle: string;
  zones: string[];
  /** Floor side, e.g. "A1–A26", "B1–B34", "B35–B68". */
  side: string;
  /** Packages currently in the aisle's hamper. */
  hamper: number;
  stowers: string[];
  routes: number;
}
export interface StowV2 {
  clusters: StowCluster[];
  fingers: Finger[];
  aisles: StowAisle[];
  aisles_per_stower: number | null;
  aisle_rule: { min: number; max: number };
  stow_assignment: { login: string; aisles: string[] }[];
  help_stows: number;
  /** Non-conveyables: sorted by zone range into the NC cage, then stowed by hand. */
  nc: { cage: number; by_zone_range: Record<string, number>; inducted: number; stowers: string[] };
}

// --- package status tree -------------------------------------------------------------
export interface StatusRow {
  status: string;
  [column: string]: string | number;
}
export interface StatusGroup {
  group: string;
  rows: StatusRow[];
  [column: string]: string | number | StatusRow[];
}
export interface StatusTree {
  by: "cycle" | "window";
  columns: string[];
  groups: StatusGroup[];
  total: number;
}
export interface AgeingRow {
  status: string;
  total: number;
  [bucket: string]: string | number;
}
export interface AgeingGroup {
  group: string;
  rows: AgeingRow[];
  total: number;
  [bucket: string]: string | number | AgeingRow[];
}
export interface AgeingV2 {
  buckets: string[];
  forward: AgeingGroup[];
  reverse: AgeingGroup[];
  missing_packages: { tracking_id: string; status: string; age_days: number; resolution: string | null }[];
  lost_packages: { tracking_id: string; status: string; age_days: number; resolution: string | null }[];
  scrubs: { kind: string; minute: number; resolved: number }[];
}
export interface PackageListItem {
  tracking_id: string;
  group: string;
  status: string;
  cycle: string;
  route: string;
  container: string | null;
  planned: boolean;
  location: string | null;
  size?: PackageSize | string | null;
  cluster?: string | null;
  /** Sort zone slot, e.g. "B19-3C". */
  sort_zone?: string | null;
  minutes_in_state?: number | null;
}

// --- plan vs actual ------------------------------------------------------------------
export interface PvaInterval {
  start: number;
  label: string;
  receive_planned: number;
  receive_actual: number | null;
  induct_planned: number;
  induct_actual: number | null;
  induct_auto_planned: number;
  induct_auto_actual: number | null;
  induct_manual_planned: number;
  induct_manual_actual: number | null;
  stow_planned: number;
  stow_actual: number | null;
  pick_planned: number;
  pick_actual: number | null;
  labor: Record<string, number | null>;
  stowers: number | null;
}
export interface PlanTotals {
  show_hours: number;
  needed_hours: number;
  tph_with_indirect: number | null;
  tph_without_indirect: number | null;
  indirect_allowance: number;
}
export interface PlanVsActual {
  intervals: PvaInterval[];
  target_induct_pph: number;
  target_stow_pph: number;
  labor_groups: string[];
  plan_totals: PlanTotals;
  note: string;
}

// --- associates by path --------------------------------------------------------------
export interface InductAssoc {
  associate: string;
  pph: number | null;
  hours: number;
  total_packages: number;
  active: boolean;
  location: string;
}
export interface StowAssoc {
  associate: string;
  pph: number | null;
  hours: number;
  total_packages: number;
  fsaf: number;
  fsaf_dpmo: number | null;
  stow_scan_to_ps: number;
  spot_checks: number;
  spot_check_dpmo: number | null;
  active: boolean;
  last_location: string;
  cluster: string | null;
}
export interface PickAssoc {
  associate: string;
  picklist_assigned: boolean;
  time_since_last_activity_min: number | null;
  picklist_id: string | null;
  current_picklist_minutes: number | null;
  idle_between_picklists_min: number;
  last_location: string;
  hours: number;
  units: number;
}
export interface AssociatePerformance {
  induct: InductAssoc[];
  stow: StowAssoc[];
  pick: PickAssoc[];
  pick_summary: { total: number; with_picklist: number; without_picklist: number };
  governance: string;
}

// --- shift plan / opportunities / rotation --------------------------------------------
export interface WorkGroupRow {
  name: string;
  window: string;
  start_minute: number;
  end_minute: number;
  attendance: number;
  scheduled: number;
  needed_peak: number;
  expected_headcount: number;
  expected_show_hours: number;
  paths: string[];
  roster_given?: boolean;
}
export interface PathRow {
  path: string;
  label: string;
  hc: number[];
  hours: number;
}
export interface PlanGroup {
  group: string;
  hc: number[];
  volume: number[];
  paths: PathRow[];
}
export interface LaborPlanV2 {
  cycles: { cycle: string; total_volume: number; planned_volume: number; sideline_rts: number; planned_rollover: number }[];
  totals: PlanTotals;
  work_groups: WorkGroupRow[];
  hours: string[];
  hour_minutes: number[];
  total_volume: number[];
  groups: PlanGroup[];
  needed_by_hour: number[];
  available_by_hour: number[];
  gap_by_hour: number[];
  provenance: string;
}
export interface Opportunity {
  id: string;
  type: "VET" | "VTO";
  frame: string;
  time_frame: string;
  frame_start: number;
  headcount: number;
  posted_at: number;
  posted_clock: string;
  window_close: number;
  window_close_clock: string;
  status: "open" | "closed";
  window: "Open" | "Closed";
  submitted: number;
  accepted: number;
  source: string;
  submissions: { login: string; clock: string }[];
  closed_clock?: string;
  closed_reason?: string;
}
export interface OpportunitiesView {
  opportunities: Opportunity[];
  recommendations: { type: "VET" | "VTO"; frame: string; time_frame: string; headcount: number }[];
  rule: string;
  signup_window_minutes: number;
}
export interface RotationRow {
  login: string;
  rotation_priority: "High" | "Low" | "None";
  disallowed_paths: string[];
  trained_paths: string[];
  history: string[];
  recommended_path: string | null;
  flex: boolean;
  vet: boolean;
  vto: boolean;
  called_out: boolean;
}
export interface ShiftPlanV2 {
  pre_shift: LaborPlanV2;
  next_day: LaborPlanV2 | null;
  next_day_version: number | null;
  next_day_label: string;
  opportunities: OpportunitiesView;
  rotation: {
    rows: RotationRow[];
    stats: { solver?: string; slots?: number; filled?: number; unfilled?: number; violations?: number; compliance?: number; runs?: number; clock?: string; rerun?: boolean };
    run: boolean;
    max_consecutive: number;
    disallow_rule: string;
  };
  ofd_date: string;
}

// --- cycles / settings / work items / chapters -------------------------------------
export interface CycleRow {
  cycle: string;
  assigned_node: string;
  force_induct: boolean;
  force_until?: string | null;
  active_until: string | null;
  dynamic_plan: boolean;
  induct_blocked: boolean;
}
export interface CyclesView {
  banner: string | null;
  phase: "induct" | "sequencing" | "pick_stage";
  induct_end: string;
  sequencing: { requested_at: string | null; done_at: string | null; minutes: number; in_progress: boolean };
  cycles: CycleRow[];
  pick_started: boolean;
  pick_start: string;
  on_floor_missed_cycle: number;
  next_cycle: number;
  held_wrong_cycle: number;
  force_staged: number;
  changes: { clock: string; action: string; packages?: number; minutes?: number; hours?: number }[];
  delivery_windows: string[];
  max_force_induct_minutes: number;
}
export interface SettingsView {
  values: Record<string, unknown> & {
    stow_wip_lower_min: number;
    stow_wip_upper_min: number;
    stow_wip_compliance_target: number;
    induct_dwell_minutes: number;
    breaks: { start_minute: number; minutes: number; label: string }[];
  };
  editable: string[];
  provenance: Record<string, string>;
  ops_clock: { activity: string; scheduled: string; current: string }[];
  breaks: { break: string; category: "Paid" | "Unpaid"; start: string; end: string; minutes: number }[];
  wip_settings: { metric: string; current: number }[];
  indirect_hc: { process: string; rule: string }[];
  site_profile: Record<string, unknown> & {
    induct_end?: string;
    sequencing_minutes?: number;
    wave_minutes?: number;
  };
}
export interface WorkItem {
  id: string;
  kind: string;
  category: string;
  process: string;
  priority: 1 | 2 | 3;
  title: string;
  owner: string;
  associate: string | null;
  started_by: "system" | "agent" | "person" | string;
  ref: string | null;
  created: number;
  created_clock: string;
  expires_at: number;
  expires_clock: string;
  state: "pending" | "done" | "expired" | "dismissed";
  closed_clock?: string | null;
  resolution?: string | null;
  carried?: boolean;
  recommendation_id?: number;
}
export interface WorkItemsView {
  summary: {
    pending: number;
    by_category: Record<string, number>;
    high_priority: number;
    completed_today: number;
    expired_today: number;
    dismissed_today: number;
    carried_over: number;
    agent_recommendations?: number;
  };
  items: WorkItem[];
}
export interface Chapter {
  minute: number;
  clock: string;
  title: string;
}

/** The v2 additions to `views` in the live state. */
export interface ViewsV2 {
  receive_v2: ReceiveV2;
  induct_v2: InductV2;
  stow_v2: StowV2;
  dwell_v2: { by_cycle: StatusTree; by_window: StatusTree };
  ageing_v2: AgeingV2;
  plan_vs_actual: PlanVsActual;
  associate_performance: AssociatePerformance;
  shift_plan_v2: ShiftPlanV2;
  cycles: CyclesView;
  settings: SettingsView;
  work_items_v2: WorkItemsView;
  metric_specs: Record<string, MetricSpec>;
  chapters: Chapter[];
  /** v2.3 floor instructions (physical actions waiting / done / expired). */
  floor_tasks?: FloorTasksView;
}

export interface ShiftReport {
  session: Record<string, unknown>;
  metrics: Record<string, { key: string; value: number | null; target: number | null; unit: string; inputs?: MetricInputs }>;
  dea: { topic: string; title: string; headline: string; sections: { title: string; lines: string[] }[] };
  otd: { topic: string; title: string; headline: string; sections: { title: string; lines: string[] }[] };
  work_items: WorkItemsView["summary"];
  cycles: CyclesView;
  tomorrow: {
    truckfile_version: number;
    plan_version: number | null;
    totals: PlanTotals | null;
    opportunities: OpportunitiesView;
    rotation: ShiftPlanV2["rotation"]["stats"];
  };
  simulated: true;
}

// --- trip tracking (real basemap, fictional facilities & trips from the truckfile) ------
export interface TripPoint {
  lat: number;
  lon: number;
}
export type TripDay = "today" | "tomorrow";
export interface TripAlert {
  /** weather | sea_state | delay | cancelled | needed_by */
  kind: string;
  /** 1 advisory, 2 warning, 3 severe */
  severity: number;
  severity_label?: string;
  text: string;
  where?: string;
  km_ahead?: number | null;
  clock?: string | null;
  system?: string | null;
  observed?: boolean;
  evidence: "observation" | "calculated" | "prediction";
}
/** An arrival or departure at a stop: actual once it happened, else ETA. */
export interface TripStopTime {
  scheduled: string | null;
  value: string | null;
  kind: "actual" | "eta";
  /** Source of an actual: A automatic (geofence), M manual, Y yard gate (observed labels, inferred meaning). */
  source: "A" | "M" | "Y" | null;
  delta_minutes: number | null;
  /** "on time" | "1h 14m early" | "2h 30m late" */
  delta_text: string | null;
}
export interface TripNextStop {
  seq: number;
  code: string;
  arrival: TripStopTime;
}
export interface WeatherRisk {
  level: string;
  severity: number;
  road_minutes: number;
  ferry: string | null;
  text: string;
  evidence: "prediction";
  provenance: "proposed";
}
export interface TripSummary {
  trip_id: string;
  day?: TripDay;
  origin: string;
  status: string;
  location: string | null;
  position: TripPoint | null;
  eta: string;
  planned_arrival?: string;
  known_delay_minutes: number;
  via_ferry: boolean;
  volume: number | null;
  /** Leg paths [[lat, lon], [lat, lon]] (overview only). */
  legs?: number[][][];
  leg_modes?: ("road" | "ferry")[];
  alerts?: TripAlert[];
  next_stops?: TripNextStop[];
  distance_km?: number;
  duration?: string;
  needed_by?: { clock: string; label: string; at_risk: boolean; provenance: "proposed" };
  detached_trailer?: boolean;
  ferry_sailing?: string | null;
  tractor?: string | null;
  trailer?: string | null;
  watched?: boolean;
  facility_sequence?: string;
  weather_risk?: WeatherRisk | null;
}
export interface TripDetailLeg {
  from: string;
  to: string;
  mode: "road" | "ferry";
  planned_depart: string;
  planned_arrive: string;
  expected_depart: string;
  expected_arrive: string;
  km?: number;
  path: number[][];
}
export interface TripStop {
  seq: number;
  code: string;
  label?: string;
  type: string;
  lat: number;
  lon: number;
  planned: string;
  expected?: string;
  arrival?: TripStopTime;
  departure?: TripStopTime;
  /** "Live load" | "Live unload" | "Drop trailer (waits in yard)" | "Ferry check-in…" | "Disembark…" */
  handling?: string;
  dock?: {
    scheduled_start: string | null;
    scheduled_finish: string | null;
    started: string | null;
    finished: string | null;
    started_delta: string | null;
    trailer_ready: string | null;
    door: number | null;
    held_minutes?: number;
  } | null;
  tractor?: string | null;
  trailer?: string | null;
  load?: { packages: number; weight_kg: number; volume_m3: number };
  weather?: {
    at: string;
    kind: "observed" | "forecast";
    condition: string;
    severity: number;
    wind_kph: number;
    gust_kph: number;
    rain_mm_h: number;
    temp_c: number;
  };
  state?: "completed" | "current" | "upcoming";
}
export interface TripTimelineEntry {
  minute?: number;
  clock: string;
  event: string;
  place: string;
  duration_minutes: number | null;
}
export interface TripPlace {
  code: string;
  lat: number;
  lon: number;
  type: string;
  label: string;
}
export interface TripMapInfo {
  places: TripPlace[];
  center: TripPoint;
  zoom: number;
  attribution: string;
  tiles: string;
}
export interface TripDetail extends Omit<TripSummary, "legs"> {
  origin_label?: string;
  ferry_sailing?: string | null;
  operator_type: "single" | "team";
  tractor: string | null;
  trailer: string | null;
  containers: number | null;
  planned_arrival?: string;
  door: number | null;
  unload_sequence: number | null;
  watched: boolean;
  legs: TripDetailLeg[];
  stops: TripStop[];
  timeline: TripTimelineEntry[];
  issues: { kind: string; detail?: string; text?: string; revisions?: number }[];
  alerts: TripAlert[];
  weather: { risk: WeatherRisk | null; worst: (WeatherConditions & { clock: string; lat: number; lon: number }) | null; alerts: TripAlert[] };
  details: {
    contract_type: string;
    contract_id: string;
    carrier: string;
    carrier_group: string;
    tender_status: string;
    operator_type: string;
    transport_plan: string;
    lane: string;
    facility_sequence: string;
    ferry_booking: string | null;
    drivers: string[];
    manifest_requests: number;
    documents: string[];
    total_cost: number | null;
    provenance: "synthetic";
  };
  detached_trailer: boolean;
  distance_km: number;
  duration: string;
  first_stop: string | null;
  next_stops: TripNextStop[];
  needed_by: { clock: string; label: string; at_risk: boolean; provenance: "proposed" };
  map: TripMapInfo;
  note: string;
}

// --- weather updates & forecast (synthetic model, v2.2) -------------------------------
export interface WeatherConditions {
  condition: string;
  /** 0 none, 1 advisory, 2 warning, 3 severe */
  severity: number;
  severity_label: string;
  temp_c: number;
  wind_kph: number;
  gust_kph: number;
  rain_mm_h: number;
  visibility_km: number;
  wave_m: number | null;
  system: string | null;
  observed: boolean;
}
export interface WeatherSystemRow {
  id: string;
  kind: "rain" | "heavy_rain" | "wind" | "fog" | "gale";
  label: string;
  severity: number;
  severity_label: string;
  lat: number;
  lon: number;
  radius_km: number;
  strength: number;
  heading: string | null;
  speed_kph: number;
  until: string;
  observed: boolean;
}
export interface PlaceForecast {
  code: string;
  label: string;
  type: string;
  lat: number;
  lon: number;
  now: WeatherConditions;
  hourly: (WeatherConditions & { offset_h: number; clock: string })[];
  worst: WeatherConditions;
  is_port: boolean;
}
export interface CrossingStep {
  offset_h: number;
  clock: string;
  wave_m: number | null;
  sea_state: string | null;
  wind_kph: number;
  gust_kph: number;
  condition: string;
  sailing_risk: string;
  risk_severity: number;
}
export interface CrossingForecast {
  crossing: string;
  from: string;
  to: string;
  now: CrossingStep;
  steps: CrossingStep[];
  worst: CrossingStep;
  next_sailings: string[];
  path: number[][];
}
export interface WeatherView {
  now: string;
  station: PlaceForecast;
  places: PlaceForecast[];
  crossings: CrossingForecast[];
  /** Weather systems on the map now and every 3 h ahead. */
  steps: { offset_h: number; clock: string; systems: WeatherSystemRow[] }[];
  warnings: { where: string; severity: number; severity_label: string; text: string }[];
  thresholds: Record<string, number | string>;
  note: string;
}

export const runtimeV2Api = {
  trips: (day: TripDay = "today") =>
    api.get<{ day: TripDay; trips: TripSummary[]; map: TripMapInfo }>(`/runtime/sessions/${SID}/trips?day=${day}`),
  trip: (id: string) => api.get<TripDetail>(`/runtime/sessions/${SID}/trips/${encodeURIComponent(id)}`),
  weather: (hours = 12) => api.get<WeatherView>(`/runtime/sessions/${SID}/weather?hours=${hours}`),
  seek: (minute: number) => api.post<Record<string, unknown>>(`/runtime/sessions/${SID}/seek`, { minute }),
  updateSettings: (values: Partial<Record<"stow_wip_lower_min" | "stow_wip_upper_min" | "stow_wip_compliance_target" | "induct_dwell_minutes", number>>) =>
    api.patch<Record<string, unknown>>(`/runtime/sessions/${SID}/settings`, values),
  workItem: (id: string, verb: "complete" | "dismiss") =>
    api.post<WorkItem>(`/runtime/sessions/${SID}/work-items/${encodeURIComponent(id)}/${verb}`),
  packages: (params: { group: string; status?: string; column?: string; by?: "cycle" | "window" }) => {
    const q = new URLSearchParams(Object.entries(params).filter(([, v]) => v) as [string, string][]);
    return api.get<{ count: number; items: PackageListItem[] }>(`/runtime/sessions/${SID}/packages?${q.toString()}`);
  },
  report: () => api.get<ShiftReport>(`/runtime/sessions/${SID}/report`),
};

function useInvalidating<TArgs, TOut>(fn: (a: TArgs) => Promise<TOut>) {
  const qc = useQueryClient();
  return useMutation({ mutationFn: fn, onSuccess: () => qc.invalidateQueries({ queryKey: ["live-state"] }) });
}

export const useSeek = () => useInvalidating(runtimeV2Api.seek);
export const useUpdateSettings = () => useInvalidating(runtimeV2Api.updateSettings);
export const useWorkItem = () =>
  useInvalidating(({ id, verb }: { id: string; verb: "complete" | "dismiss" }) => runtimeV2Api.workItem(id, verb));
export const usePackages = (params: { group: string; status?: string; column?: string; by?: "cycle" | "window" } | null) =>
  useQuery({
    queryKey: ["packages", params],
    queryFn: () => runtimeV2Api.packages(params!),
    enabled: !!params,
  });
export const useReport = () => useQuery({ queryKey: ["shift-report"], queryFn: runtimeV2Api.report });

/** Trip list for the all-trips map; same 1 s cadence as the live state. */
export const useTrips = (day: TripDay = "today") =>
  useQuery({
    queryKey: ["trips", day],
    queryFn: () => runtimeV2Api.trips(day),
    refetchInterval: 1000,
    refetchIntervalInBackground: false,
  });
/** One trip's tracking detail; same 1 s cadence as the live state. */
export const useTrip = (id: string | undefined) =>
  useQuery({
    queryKey: ["trip", id],
    queryFn: () => runtimeV2Api.trip(id as string),
    enabled: !!id,
    refetchInterval: 1000,
    refetchIntervalInBackground: false,
  });
/** Weather updates & forecast; weather moves slowly, so a 5 s cadence. */
export const useWeather = (hours = 12) =>
  useQuery({
    queryKey: ["weather", hours],
    queryFn: () => runtimeV2Api.weather(hours),
    refetchInterval: 5000,
    refetchIntervalInBackground: false,
  });
