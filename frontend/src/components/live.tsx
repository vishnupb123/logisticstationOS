// Shared live-page helpers: the gate every live page renders through, an
// action button that applies a lever to the simulated station and shows the
// honest effect, simple tabs, and a status pill.
import { type ReactNode, useState } from "react";
import { type LiveState, type StationAction, useStation, useStationAction } from "../api/runtime";
import { usePolicyMap } from "../api/v23";
import { ErrorState, LoadingState } from "./QueryStates";
import "./live.css";
import "./WhoDoesWhat.css";

export function LiveGate({ children }: { children: (s: LiveState) => ReactNode }) {
  const q = useStation();
  if (q.isLoading) return <LoadingState />;
  if (q.error) return <ErrorState error={q.error} />;
  if (!q.data) return null;
  return <>{children(q.data)}</>;
}

export function ActButton({
  action,
  label,
  variant = "default",
  testId,
  confirm,
}: {
  action: StationAction;
  label: string;
  variant?: "default" | "primary" | "danger";
  testId?: string;
  confirm?: string;
}) {
  const m = useStationAction();
  const policy = usePolicyMap().get(action.kind);
  const isFloor = policy?.class === "floor";
  const [effect, setEffect] = useState<{ text: string; floor: boolean } | null>(null);
  return (
    <span className="act">
      <button
        className={`button button--sm${variant === "default" ? "" : ` button--${variant}`}`}
        disabled={m.isPending}
        data-testid={testId}
        data-action-class={policy?.class}
        title={isFloor ? `Issues a floor instruction — ${policy?.steps ?? "done by a person on the floor"}` : undefined}
        onClick={() => {
          if (confirm && !window.confirm(confirm)) return;
          m.mutate(action, { onSuccess: (r) => setEffect({ text: r.effect, floor: !!r.floor }) });
        }}
      >
        {m.isPending ? "…" : label}
        {isFloor && !m.isPending && (
          <span className="act__floor-tag" aria-hidden>
            ⚑ floor
          </span>
        )}
      </button>
      {effect && (
        <span
          className={`act__effect${effect.floor ? " act__effect--floor" : effect.text.startsWith("no-op") ? " act__effect--noop" : ""}`}
          role="status"
          data-floor={effect.floor ? "true" : undefined}
        >
          {effect.text}
          {effect.floor && <> → mark done in Work Items once done on the floor</>}
        </span>
      )}
      {m.error && <span className="act__effect act__effect--noop">{String(m.error.message)}</span>}
    </span>
  );
}

export function Tabs<T extends string>({
  tabs,
  value,
  onChange,
}: {
  tabs: readonly T[] | readonly { key: T; label: ReactNode }[];
  value: T;
  onChange: (t: T) => void;
}) {
  const items = (tabs as (T | { key: T; label: ReactNode })[]).map((t) =>
    typeof t === "string" ? { key: t as T, label: t as ReactNode } : t,
  );
  return (
    <div className="cc-tabs" role="tablist">
      {items.map((t) => (
        <button
          key={t.key}
          role="tab"
          aria-selected={value === t.key}
          className={"cc-tab" + (value === t.key ? " cc-tab--active" : "")}
          onClick={() => onChange(t.key)}
        >
          {t.label}
        </button>
      ))}
    </div>
  );
}

const TONE: Record<string, string> = {
  departed: "good",
  staged: "good",
  arrived: "good",
  finished: "good",
  on_road: "info",
  loading: "info",
  checked_in: "info",
  picking: "info",
  unloading: "info",
  running: "good",
  online: "good",
  staging: "warn",
  ready: "warn",
  in_yard: "warn",
  en_route: "info",
  left_no_swipe: "bad",
  returned: "good",
  degraded: "warn",
  low_battery: "warn",
  jam: "bad",
  planned: "warn",
  down: "bad",
  cancelled: "bad",
  no_show: "bad",
  grounded: "bad",
  vsa: "info",
  vsa_fix: "warn",
};

export function Pill({ value, label }: { value: string; label?: string }) {
  return <span className={`pill pill--${TONE[value] ?? "neutral"}`}>{label ?? value.replace(/_/g, " ")}</span>;
}

export function Stat({ label, value, sub }: { label: string; value: ReactNode; sub?: ReactNode }) {
  return (
    <div className="mini-stat">
      <div className="mini-stat__label">{label}</div>
      <div className="mini-stat__value tabular">{value}</div>
      {sub && <div className="mini-stat__sub">{sub}</div>}
    </div>
  );
}

export function StatRow({ children }: { children: ReactNode }) {
  return <div className="mini-stats">{children}</div>;
}

/** Induct FPH "completion risk": at the current rate the remaining volume will
 * not be inducted before induct ends (metric engine input `completion_risk`). */
export function CompletionRiskFlag({ inputs }: { inputs?: Record<string, unknown> }) {
  if (!inputs?.completion_risk) return null;
  const vol = typeof inputs.volume_remaining === "number" ? inputs.volume_remaining : null;
  const hrs = typeof inputs.remaining_belt_hours === "number" ? inputs.remaining_belt_hours : null;
  return (
    <span
      className="risk-flag"
      data-testid="completion-risk"
      title={vol !== null && hrs !== null ? `${vol.toLocaleString()} packages left · ${hrs} belt-hours remaining` : undefined}
    >
      <span aria-hidden>▲</span> Completion risk
    </span>
  );
}
