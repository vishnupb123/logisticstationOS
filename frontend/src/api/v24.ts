// StationOS v2.4 contract: the PM shift & yard (one PM associate, the leaders
// on site, yard trucks with their two-phase GTDR), missing parcels (stow
// buffered too long, with a bag locator and a physical bag search that is a
// floor instruction), the next-shift pack and the PDFs. Types mirror the
// backend by hand (no codegen). Synthetic data only.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { BASE_URL, api } from "./client";
import type { PickHcIn, PickHcOut, PlanOption, TphIn, TphOut } from "./v23";

const SID = "default";

// --- PM shift & yard ----------------------------------------------------------------
export interface LeaderShift {
  shift: string;
  start: string;
  end: string;
  supervisors: number;
  managers: number;
  associates: number;
  people: string[];
  duties: string;
}
export interface GtdrPhase {
  phase: "outside" | "inside" | string;
  label: string;
  items: string[];
  status: "done" | "to_do" | "in_progress" | string;
  done_clock: string | null;
  by: string | null;
}
export interface GtdrRecord {
  gtdr_id: string;
  direction: string;
  trailer: string;
  place: string;
  scheduled: string;
  actual: string | null;
  delay_minutes: number;
  door: number | null;
  units: number;
  pallets: number;
  reason: string;
  seal: string | null;
  status: string;
  opened_clock: string;
  filed_clock: string | null;
  phases: GtdrPhase[];
  truck: string;
  phases_done_clock: string | null;
}
export interface YardTruck {
  id: string;
  type: "next_day_linehaul" | "pallet_truck" | "skip_truck" | string;
  type_label: string;
  eta_minute: number;
  eta_clock: string;
  status: string;
  arrived_clock: string | null;
  departed_clock: string | null;
  door: number | null;
  units: number;
  unloaded: number;
  trip_id: string | null;
  origin: string;
  planned_for: string | null;
  late_minutes: number;
  why: string | null;
  gtdr: string[];
  trailer: string;
  gtdr_records: GtdrRecord[];
}
export interface PmChore {
  key: string;
  label: string;
  done: number;
  total: number;
  when: string;
}
export interface PmShiftView {
  now_clock: string;
  on_site: { supervisors: number; managers: number; pm_associates: number; shifts: string[] };
  leaders: LeaderShift[];
  associate: {
    login: string;
    task: string | null;
    task_detail: string | null;
    busy_minutes: number;
    minutes_by_duty: Record<string, number>;
    shift: string;
    utilisation: number;
  };
  trucks: YardTruck[];
  truck_types: Record<string, string>;
  chores: PmChore[];
  compactor: { loads: number; capacity: number; full: boolean };
  pallet_trailer: { stacks: number; capacity: number; shipped_stacks: number; at_bay: number };
  on_floor_for_tomorrow: number;
  /** Work still open while the PM associate is on shift (empty once off shift). */
  outstanding: string[];
  /** What is handed to the next shift — empty until the PM associate is off shift. */
  handover: string[];
  ended: boolean;
  log: { clock: string; what: string }[];
  gtdr_rule: string;
  simulated: true;
}

// --- missing parcels ----------------------------------------------------------------
export interface BagCandidate {
  bag: string;
  route_id: string | null;
  probability: number;
  cumulative: number;
  cluster_parcels: number;
  stowed_by: string[];
  last_stow_clock: string | null;
  note?: string;
}
export interface Locator {
  id: string;
  candidates: BagCandidate[];
  bags_to_80: number;
  bags_in_aisle: number;
  cluster_size: number;
  method: string;
}
export type MissingStatus = "missing" | "searching" | "not_found" | "found" | "stowed_late" | "left_with_wrong_route" | "rolled_over";
export interface MissingParcel {
  id: string;
  tracking_id: string;
  size: string;
  aisle: string;
  route_id: string;
  bag: string;
  hamper_minute: number;
  hamper_clock: string;
  flagged_minute: number;
  flagged_clock: string;
  status: MissingStatus | string;
  searched: string[];
  searches: { clock: string; bags: string[]; by: string }[];
  found_in: string | null;
  resolved_clock: string | null;
  resolution: string | null;
  agent_action: unknown;
  /** The floor instruction (FL-…) a search is waiting on; status is "searching" meanwhile. */
  search_task?: string | null;
  locator?: Locator;
  recommended_bags?: string[];
}
export interface MissingSummary {
  missing_open: number;
  flagged: number;
  found: number;
  found_first_search: number;
  stowed_late: number;
  left_with_wrong_route: number;
  fsaf_today: number;
  over_threshold_backlog?: number;
}
export interface MissingParcelsView {
  threshold_minutes: number;
  stow_buffered_now: number;
  near_threshold: number;
  /** Stow buffered 60+ min in a backed-up hamper (nothing after it stowed yet) — NOT missing. */
  over_threshold_backlog?: number;
  oldest_minutes: number;
  by_aisle: { aisle: string; stow_buffered: number; oldest_minutes: number }[];
  items: MissingParcel[];
  summary: MissingSummary;
  how: string[];
  simulated: true;
}
/** What POST …/search returns: the action record (a floor instruction was issued). */
export interface SearchResult {
  kind: string;
  minute: number;
  clock: string;
  source: string | null;
  effect: string;
  floor: boolean;
}
/** The bag pattern the backend accepts (422 otherwise). "HAMPER" = still in the hamper / on the floor. */
export const BAG_RE = /^[A-Z0-9/-]{1,16}$/;
export const HAMPER = "HAMPER";
export const OPEN_STATUSES = new Set(["missing", "searching", "not_found"]);

// --- next-shift pack ----------------------------------------------------------------
export interface Risk {
  severity: "high" | "medium" | "low";
  risk: string;
  detail: string;
  mitigation: string;
  owner: string;
}
export interface TruckToCome {
  trip_id: string;
  origin: string;
  via_ferry: boolean;
  sailing: string | null;
  planned: string;
  eta: string;
  eta_minute: number;
  delay: number;
  units: number;
  status: string;
  added: boolean;
  last_checked: string | null;
}
export interface TruckHere {
  trip_id: string;
  origin: string;
  arrived: string;
  units: number;
  on_floor: number;
  on_trailer: number;
}
export interface NextWave {
  wave: number;
  stage_by: string;
  routes: number;
  cumulative_routes: number;
  capacity_minutes: number;
  required_minutes: number;
  difference_minutes: number;
  at_risk: boolean;
  routes_at_risk: number;
  routes_ahead: number;
  heads_needed: number;
  formulas: Record<string, string>;
  provenance: string;
}
export interface NextShiftPack {
  ready: boolean;
  date: string;
  generated_clock: string;
  truckfile_version: number;
  final_published_clock: string | null;
  plan_version: number | null;
  plan_status: "draft" | "approved" | null;
  volume: {
    already_on_floor: number;
    arrived_on_trailer: number;
    linehaul_in_time: number;
    linehaul_at_risk: number;
    cancelled: number;
    carryover: number;
    rollover: number;
    cluster_transfer: number;
    reattempt: number;
    late_trailer: number;
    wrong_route?: number;
    ofd_volume: number;
    /** In-time linehauls not yet here (excludes what is on the floor or on an early trailer). */
    still_to_come?: number;
  };
  trucks_to_come: TruckToCome[];
  trucks_already_here: TruckHere[];
  plan: {
    needs: { routes: number; spr: number; tph: number; by_role: Record<string, number>; headcount: number; labor_hours: number };
    show: { scheduled: number; called_out: number; vto_accepted: number; vet_accepted: number; pending_offers: number; expected: number };
    gap: number;
    options: { options: PlanOption[]; recommended: string; same_staffing: boolean; why: string; expected_show?: number; rule: string };
    totals: { show_hours: number; needed_hours: number; tph_with_indirect: number; tph_without_indirect: number; indirect_allowance?: number };
    offers_recommended: { type: string; frame: string; headcount: number }[];
    rotation_compliance: number | null;
    rotation_violations: number;
    assignments: { path: string; path_label: string; role: string; where: string; login: string | null; ok: boolean; vet: boolean; history: string[]; note: string }[];
    zones: { zone: string; aisles: string; volume: number }[];
  } | null;
  opportunities: { id?: string; type: string; time_frame: string; headcount: number; accepted?: number; submitted?: number }[];
  calculators: {
    tph: { inputs: TphIn; result: TphOut };
    pick_hc: { inputs: PickHcIn; result: PickHcOut };
    progress: NextWave[];
    rct_source: string;
    note: string;
  } | null;
  leaders: LeaderShift[];
  pm_handover: string[];
  risks: Risk[];
  simulated: true;
}

// --- shift report additions ---------------------------------------------------------
export interface ReportV24 {
  missing_parcels?: MissingSummary;
  pm_shift?: { trucks: number; handover: string[] };
}

// --- api ----------------------------------------------------------------------------
export const v24Api = {
  pmShift: () => api.get<PmShiftView>(`/runtime/sessions/${SID}/pm-shift`),
  missing: () => api.get<MissingParcelsView>(`/runtime/sessions/${SID}/missing-parcels`),
  search: ({ id, bags }: { id: string; bags: string[] }) =>
    api.post<SearchResult>(`/runtime/sessions/${SID}/missing-parcels/${encodeURIComponent(id)}/search`, { bags }),
  nextShift: () => api.get<NextShiftPack>(`/runtime/sessions/${SID}/next-shift`),
};

/** Direct links to the PDFs (attachments). The next-shift PDF is 409 before the final truckfile/plan exists. */
export const NEXT_SHIFT_PDF_URL = `${BASE_URL}/runtime/sessions/${SID}/next-shift.pdf`;
export const REPORT_PDF_URL = `${BASE_URL}/runtime/sessions/${SID}/report.pdf`;

// --- hooks --------------------------------------------------------------------------
/** PM shift & yard; refreshed every 5 s with the simulated clock. */
export const usePmShift = () =>
  useQuery({ queryKey: ["pm-shift"], queryFn: v24Api.pmShift, refetchInterval: 5000, refetchIntervalInBackground: false });

/** Missing parcels + stow-buffered dwell; refreshed every 5 s. */
export const useMissingParcels = () =>
  useQuery({ queryKey: ["missing-parcels"], queryFn: v24Api.missing, refetchInterval: 5000, refetchIntervalInBackground: false });

/** The next-shift pack; refreshed every 10 s (it changes with truckfile refreshes and the plan). */
export const useNextShift = () =>
  useQuery({ queryKey: ["next-shift"], queryFn: v24Api.nextShift, refetchInterval: 10_000, refetchIntervalInBackground: false });

/** Issue a bag search (a floor instruction). Nothing changes on the record until it is done on the floor. */
export function useSearchBags() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: v24Api.search,
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["live-state"] });
      qc.invalidateQueries({ queryKey: ["missing-parcels"] });
    },
  });
}
