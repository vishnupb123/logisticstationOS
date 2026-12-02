// StationOS v2.3 contract: every action has one class — `auto` (agents do it
// alone), `system` (a plan/system change a person approves) or `floor` (a
// physical instruction: approving only issues it; the record changes when a
// supervisor marks it done, and 15 min later StationOS checks whether the
// expected effect showed in the data). Plus associate performance, the
// station calculators and tomorrow's shift plan. Types mirror the backend by
// hand (no codegen). Synthetic data only.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ApiError, BASE_URL, api } from "./client";

const SID = "default";

// --- action policy ------------------------------------------------------------------
export type ActionClass = "auto" | "system" | "floor";
export interface ActionPolicy {
  kind: string;
  class: ActionClass;
  system: string;
  label: string;
  needs_approval: boolean;
  steps: string | null;
  verify: { metric: string; direction: number; label: string } | null;
}

/** Display meta per action class (chip label, icon, pill tone, one-line meaning). */
export const CLASS_META: Record<ActionClass, { label: string; short: string; icon: string; tone: string; blurb: string }> = {
  auto: {
    label: "Auto · no approval",
    short: "Auto",
    icon: "↻",
    tone: "neutral",
    blurb: "The agents do these alone — messages, the hourly truckfile refresh, the linehaul watch list.",
  },
  system: {
    label: "Approval",
    short: "Approval",
    icon: "✓",
    tone: "info",
    blurb: "A change to a plan or system. A person approves; once approved it is applied.",
  },
  floor: {
    label: "Floor · physical",
    short: "Floor",
    icon: "⚑",
    tone: "warn",
    blurb:
      "Physical work. Approving only issues a floor instruction; the record changes when a supervisor marks it done on the floor, then StationOS checks whether the effect showed in the data.",
  },
};

// --- floor tasks --------------------------------------------------------------------
export interface FloorVerify {
  metric: string;
  label: string;
  direction: number;
  before: number | null;
  after: number | null;
  check_at?: number;
  check_clock: string;
  result: "waiting" | "seen" | "not_seen" | "inconclusive";
}
export interface FloorTask {
  id: string;
  kind: string;
  title: string;
  detail: string | null;
  steps: string | null;
  where: string | null;
  intervention: { kind: string; amount?: number; target?: string | null; params?: Record<string, unknown>; source?: string };
  requested_by: string;
  action_id: number | null;
  status: "to_do" | "done" | "expired";
  created?: number;
  created_clock: string;
  expires_at: number;
  done_clock: string | null;
  done_by: string | null;
  effect: string | null;
  work_item: string | null;
  verify: FloorVerify | null;
}
export interface FloorTasksView {
  items: FloorTask[];
  summary: { to_do: number; done: number; expired: number; effect_seen: number; effect_not_seen: number };
  sla_minutes: number;
  verify_after_minutes: number;
}

// --- associates ---------------------------------------------------------------------
export type AssocStatus = "on_floor" | "off_shift" | "vet" | "vto" | "absent";
export interface TaskPerf {
  hours: number;
  units: number;
  uph: number | null;
}
export interface AssocPerfRow {
  associate: string;
  status: AssocStatus;
  status_label: string;
  home_task: string | null;
  current_task: string | null;
  activity: string | null;
  location: string | null;
  line: string | null;
  this_shift: Record<string, TaskPerf>;
  history: Record<string, TaskPerf & { shifts: number }>;
  history_shifts: number;
  best_task: string | null;
  vs_history: Record<string, number>;
}
export interface AssociatesView {
  rows: AssocPerfRow[];
  status_counts: Record<AssocStatus, number>;
  station_avg_uph: Record<string, number>;
  tasks: { key: string; label: string }[];
  history_shifts: number;
  governance: string;
  provenance: string;
}
export interface AssociateDetail {
  associate: string;
  status: AssocStatus;
  shifts: { shift: number; days_ago: number; task: string; task_label: string; hours: number; uph: number | null; units: number }[];
  by_task: Record<string, TaskPerf & { shifts: number }>;
  this_shift: Record<string, TaskPerf>;
}

// --- calculators --------------------------------------------------------------------
export type Share = "all" | "automated" | "manual";
export interface TphIn {
  volume: number;
  sort_window_hours: number;
  automated_share: number;
  tasks: { task: string; rate: number; share: Share }[];
  staff: { group: string; staff: number; hours_each: number; direct: boolean }[];
  vet_vto_hours: number;
  targets: Record<string, number>;
}
export interface TphOut {
  tasks: { task: string; rate: number; share: Share; volume: number; hc: number; hc_required: number }[];
  sort_hc_required: number;
  staff: { group: string; staff: number; hours_each: number; direct: boolean; hours: number }[];
  vet_vto_hours: number;
  total_hours: number;
  direct_hours: number;
  tph: number | null;
  sph: number | null;
  targets: { name: string; tph: number; hours_to_bridge: number; meaning: string; met: boolean }[];
  formulas: Record<string, string>;
  provenance: string;
}
export interface PickHcIn {
  volume: number;
  routes: number;
  rct_minutes: number;
  pick_window_minutes: number;
  traffic_controllers: number;
  on_site: number;
}
export interface PickHcOut {
  spr: number | null;
  pick_heads: number;
  pick_heads_required: number;
  traffic_controllers: number;
  total_heads_required: number;
  on_site: number;
  gap: number;
  advice: string;
  formulas: Record<string, string>;
  provenance: string;
}
export interface ProgressIn {
  staging_hc: number;
  minutes_remaining: number;
  pick_lists: number;
  rct_minutes: number;
}
export interface ProgressOut {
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
export interface Wave extends ProgressOut {
  wave: number;
  stage_by_minute: number;
  routes: number;
  routes_left_in_wave: number;
  inputs: ProgressIn;
  done: boolean;
}
export interface CalculatorDefaults {
  tph: TphIn;
  pick_hc: PickHcIn;
  progress: Wave[];
  rct_observed: boolean;
  note: string;
}

// --- shift plan ---------------------------------------------------------------------
export interface PlanOption {
  key: string;
  name: string;
  planned_volume: number;
  at_risk_volume_covered: number;
  peak_heads_needed: number;
  needed_hours: number;
  paid_hours: number;
  tph: number;
  vet: number;
  vto: number;
  offer: string;
}
export interface ShiftPlanDoc {
  version: number;
  status: "draft" | "approved";
  approved_by: string | null;
  approved_clock: string | null;
  clock: string;
  label: string;
  truckfile_version?: number;
  ofd: { ofd_volume: number; linehaul_at_risk: number; linehaul_in_time?: number; carryover?: number } & Record<string, number>;
  needs: { routes: number; spr: number; headcount: number; by_role: Record<string, number>; tph?: number; labor_hours?: number };
  show: { expected: number } & Record<string, number>;
  options: {
    options: PlanOption[];
    recommended: string;
    same_staffing: boolean;
    why: string;
    rule: string;
    expected_show?: number;
  };
  offers_recommended: { type: string; frame: string; headcount: number }[];
  labor_plan: { totals: { show_hours: number; needed_hours: number; tph_with_indirect: number; tph_without_indirect: number } };
  rotation_compliance?: number;
}
export interface ShiftPlanView {
  tomorrow: string;
  truckfile_version: number | null;
  truckfile_refreshes: { clock: string; changes: number; version: number }[];
  plan: ShiftPlanDoc | null;
  history: { version: number; clock: string; label: string; truckfile_version: number; ofd_volume: number; headcount_needed: number; expected: number; gap: number }[];
  pdf_ready: boolean;
}

// --- api ----------------------------------------------------------------------------
export const v23Api = {
  policy: () => api.get<ActionPolicy[]>("/runtime/action-policy"),
  floorDone: (id: string) => api.post<FloorTask>(`/runtime/sessions/${SID}/floor-tasks/${encodeURIComponent(id)}/done`),
  associates: () => api.get<AssociatesView>(`/runtime/sessions/${SID}/associates`),
  associate: (login: string) => api.get<AssociateDetail>(`/runtime/sessions/${SID}/associates/${encodeURIComponent(login)}`),
  calculators: () => api.get<CalculatorDefaults>(`/runtime/sessions/${SID}/calculators`),
  tph: (body: TphIn) => api.post<TphOut>("/runtime/calculators/tph", body),
  pickHc: (body: PickHcIn) => api.post<PickHcOut>("/runtime/calculators/pick-headcount", body),
  pickProgress: (body: ProgressIn) => api.post<ProgressOut>("/runtime/calculators/pick-progress", body),
  shiftPlan: () => api.get<ShiftPlanView>(`/runtime/sessions/${SID}/shift-plan`),
  approvePlan: () => api.post<unknown>(`/runtime/sessions/${SID}/shift-plan/approve`),
};

/** Direct link to the plan PDF (an attachment; 409 before a plan exists). */
export const SHIFT_PLAN_PDF_URL = `${BASE_URL}/runtime/sessions/${SID}/shift-plan.pdf`;

// --- hooks --------------------------------------------------------------------------
/** The action policy is static on the server: fetch once, cache forever. */
export function useActionPolicy() {
  return useQuery({ queryKey: ["action-policy"], queryFn: v23Api.policy, staleTime: Infinity, gcTime: Infinity });
}

/** kind → policy entry (empty map while loading). */
export function usePolicyMap(): Map<string, ActionPolicy> {
  const q = useActionPolicy();
  const m = new Map<string, ActionPolicy>();
  for (const p of q.data ?? []) m.set(p.kind, p);
  return m;
}

export function useFloorDone() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: v23Api.floorDone,
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["live-state"] });
      // v2.4: a bag search done on the floor updates the missing-parcel record
      qc.invalidateQueries({ queryKey: ["missing-parcels"] });
    },
  });
}

/** Live associate list; refreshed every 5 s with the simulated clock. */
export const useAssociatesPerf = () =>
  useQuery({ queryKey: ["associates-perf"], queryFn: v23Api.associates, refetchInterval: 5000, refetchIntervalInBackground: false });

export const useAssociateDetail = (login: string | null) =>
  useQuery({ queryKey: ["associate", login], queryFn: () => v23Api.associate(login as string), enabled: !!login });

/** Today's calculator inputs (pre-filled from the live day). Progress refreshes every 10 s. */
export const useCalculatorDefaults = () =>
  useQuery({ queryKey: ["calculators"], queryFn: v23Api.calculators, refetchInterval: 10_000, refetchIntervalInBackground: false });

/** A calculator result keyed on its (debounced) inputs — the backend is the single source of truth. */
export function useCalc<I, O>(name: string, fn: (i: I) => Promise<O>, input: I | null) {
  return useQuery({
    queryKey: ["calc", name, input],
    queryFn: () => fn(input as I),
    enabled: input !== null,
    placeholderData: (prev) => prev,
    retry: false,
  });
}

export const useShiftPlan = () =>
  useQuery({ queryKey: ["shift-plan"], queryFn: v23Api.shiftPlan, refetchInterval: 5000, refetchIntervalInBackground: false });

export function useApprovePlan() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: v23Api.approvePlan,
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["shift-plan"] });
      qc.invalidateQueries({ queryKey: ["live-state"] });
    },
  });
}

/** Readable text for an API error, including FastAPI's 422 validation lists. */
export function errText(e: unknown): string {
  if (e instanceof ApiError) {
    const d = e.detail as unknown;
    if (typeof d === "string") return `${e.status}: ${d}`;
    if (Array.isArray(d)) {
      return `${e.status}: ${d
        .map((x: { loc?: unknown[]; msg?: string }) => `${String(x.loc?.slice(1).join(".") ?? "")} — ${x.msg ?? ""}`)
        .join("; ")}`;
    }
    return `${e.status}: ${JSON.stringify(d)}`;
  }
  return e instanceof Error ? e.message : String(e);
}
