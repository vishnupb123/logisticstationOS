// Shared pieces of the trip card / trip page (v2.2): severity-coded alert
// callouts, an arrival/departure time with its source tag and delta, and the
// trip status pill. Severity uses the reserved status tokens and always ships
// with an icon + a text label, never colour alone.
import { useState } from "react";
import type { TripAlert, TripStopTime } from "../api/runtimeV2";
import { Pill } from "./live";
import "./TripBits.css";

const TRIP_TONE: Record<string, string> = {
  "in transit": "en_route",
  "in-transit": "en_route",
  "on ferry": "en_route",
  arriving: "en_route",
  "waiting for sailing": "planned",
  stopped: "planned",
  "pending depart": "planned",
  "in yard": "in_yard",
  unloading: "unloading",
  unloaded: "arrived",
  arrived: "arrived",
  cancelled: "cancelled",
};

export function TripStatusPill({ status }: { status: string }) {
  return <Pill value={TRIP_TONE[status.toLowerCase()] ?? "neutral"} label={status} />;
}

const SEVERITY_LABEL = ["None", "Advisory", "Warning", "Severe"] as const;

function sevLabel(severity: number, label?: string | null) {
  return label ?? SEVERITY_LABEL[Math.max(0, Math.min(3, severity))];
}

/** Small severity icon (triangle for warning/severe, circle-i for advisory). */
export function SevIcon({ severity }: { severity: number }) {
  return (
    <span className={`sev-icon sev-icon--${Math.max(0, Math.min(3, severity))}`} aria-hidden>
      {severity >= 2 ? "▲" : severity === 1 ? "i" : "•"}
    </span>
  );
}

export function SevChip({ severity, label }: { severity: number; label?: string | null }) {
  return (
    <span className={`sev-chip sev-chip--${Math.max(0, Math.min(3, severity))}`}>
      <SevIcon severity={severity} />
      {sevLabel(severity, label)}
    </span>
  );
}

const EVIDENCE_LABEL: Record<TripAlert["evidence"], string> = {
  observation: "observed",
  calculated: "calculated",
  prediction: "prediction",
};

/** Alerts stacked as callouts, worst first; `max` shown, then a "+N more" toggle. */
export function AlertStack({ alerts, max = 3, testId }: { alerts: TripAlert[]; max?: number; testId?: string }) {
  const [open, setOpen] = useState(false);
  if (!alerts.length) return null;
  const sorted = [...alerts].sort((a, b) => b.severity - a.severity);
  const shown = open ? sorted : sorted.slice(0, max);
  const more = sorted.length - shown.length;
  return (
    <div className="alert-stack" data-testid={testId}>
      {shown.map((a, i) => (
        <div key={`${a.kind}-${i}`} className={`callout callout--${Math.max(1, Math.min(3, a.severity))}`} role="note">
          <SevIcon severity={a.severity} />
          <span className="callout__text">
            <strong>{sevLabel(a.severity, a.severity_label)}:</strong> {a.text}
          </span>
          <span className="callout__ev">{EVIDENCE_LABEL[a.evidence] ?? a.evidence}</span>
        </div>
      ))}
      {(more > 0 || open) && sorted.length > max && (
        <button type="button" className="linklike alert-stack__more" onClick={() => setOpen((o) => !o)} aria-expanded={open}>
          {open ? "Show fewer" : `+${more} more`}
        </button>
      )}
    </div>
  );
}

/** "1h 14m early" (good) / "2h late" (critical) / "on time" (muted). */
export function Delta({ t }: { t: TripStopTime }) {
  if (!t.delta_text) return null;
  const d = t.delta_minutes ?? 0;
  const cls = d > 0 ? "delta delta--late" : d < 0 ? "delta delta--early" : "delta";
  return <span className={cls}>({t.delta_text})</span>;
}

/** Actual or ETA, with the source tag in bold and the delta. */
export function StopTimeText({ t, actualWord = "Completed" }: { t: TripStopTime; actualWord?: string }) {
  if (!t.value) return <span className="muted">—</span>;
  return (
    <span className="tabular">
      <span className="muted">{t.kind === "actual" ? actualWord : "ETA"}</span> {t.value}
      {t.source && <strong className="src-tag"> ({t.source})</strong>} <Delta t={t} />
    </span>
  );
}
