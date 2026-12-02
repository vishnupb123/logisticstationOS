// Associate performance (v2.3): who is where right now, this shift's units
// per hour per task against the associate's OWN previous shifts and the
// station average, and their best task — for deployment suggestions only (a
// person decides every move; never ranking, discipline or pay). Previous-shift
// history is synthetic and display-only. Click a row for their shift history.
import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { type AssocPerfRow, type AssocStatus, errText, useAssociateDetail, useAssociatesPerf } from "../../api/v23";
import { Card } from "../../components/Card";
import { type Column, DataTable } from "../../components/DataTable";
import { DataSourceBadge } from "../../components/DataSourceBadge";
import { PageHeader } from "../../components/PageHeader";
import { ErrorState, LoadingState } from "../../components/QueryStates";
import { StatRow } from "../../components/live";
import "./AssociatePerformance.css";

const STATUSES: { key: AssocStatus; label: string; tone: string }[] = [
  { key: "on_floor", label: "On the floor", tone: "good" },
  { key: "vet", label: "VET", tone: "info" },
  { key: "vto", label: "VTO", tone: "neutral" },
  { key: "absent", label: "Absent", tone: "bad" },
  { key: "off_shift", label: "Shift ended", tone: "neutral" },
];
const STATUS_TONE = Object.fromEntries(STATUSES.map((s) => [s.key, s.tone]));

/** Ratio vs a baseline, coloured with the status tokens (icon + text, never colour alone). */
function Ratio({ v, testId }: { v: number | null | undefined; testId?: string }) {
  if (v === null || v === undefined || !Number.isFinite(v)) return <span className="muted">—</span>;
  const tone = v >= 0.95 ? "good" : v >= 0.85 ? "warn" : "bad";
  const icon = v >= 1.05 ? "▲" : v >= 0.95 ? "●" : "▼";
  return (
    <span className={`pill pill--${tone} ap-ratio tabular`} data-testid={testId} title={`${Math.round(v * 100)}% of baseline`}>
      <span aria-hidden>{icon}</span> {Math.round(v * 100)}%
    </span>
  );
}

export function AssociatePerformancePage() {
  return (
    <div>
      <PageHeader
        eyebrow="Associate"
        title="Associate performance"
        badges={<DataSourceBadge kind="simulated" />}
        actions={<Link className="button" to="/associates">By process path →</Link>}
      >
        Where every associate is right now, and this shift's units per hour per task compared with their own previous
        shifts and the station average — to suggest who could help where. Synthetic associates only.
      </PageHeader>
      <Body />
    </div>
  );
}

function Body() {
  const q = useAssociatesPerf();
  const [status, setStatus] = useState<string>("all");
  const [task, setTask] = useState<string>("current");
  const [selected, setSelected] = useState<string | null>(null);
  const d = q.data;
  const taskLabel = useMemo(() => Object.fromEntries((d?.tasks ?? []).map((t) => [t.key, t.label])), [d]);

  const rows = useMemo(() => {
    if (!d) return [];
    return d.rows
      .filter((r) => status === "all" || r.status === status)
      .filter((r) => task === "current" || r.this_shift[task] || r.history[task] || r.current_task === task);
  }, [d, status, task]);

  if (q.isLoading) return <LoadingState />;
  if (q.error) return <ErrorState error={q.error} />;
  if (!d) return null;

  const keys = new Set(d.tasks.map((t) => t.key));
  // current_task / home_task arrive as display words ("problem solve", "nc stow");
  // the per-task numbers are keyed by task key. Line them up, falling back to the
  // task this associate spent most hours on this shift.
  const taskOf = (r: AssocPerfRow): string | null => {
    if (task !== "current") return task;
    const raw = (r.current_task ?? r.home_task ?? "").replace(/\s+/g, "_");
    if (keys.has(raw)) return raw;
    const top = Object.entries(r.this_shift).sort((a, b) => b[1].hours - a[1].hours)[0];
    return top ? top[0] : null;
  };
  const cols: Column<AssocPerfRow>[] = [
    { key: "associate", label: "Associate", filter: true, render: (r) => <span className="tabular">{r.associate}</span> },
    {
      key: "status",
      label: "Status",
      value: (r) => r.status_label,
      render: (r) => <span className={`pill pill--${STATUS_TONE[r.status] ?? "neutral"}`}>{r.status_label}</span>,
    },
    {
      key: "task",
      label: task === "current" ? "Task now" : "Task",
      value: (r) => (task === "current" ? (r.current_task ?? r.home_task ?? "—") : (taskLabel[task] ?? task)),
      render: (r) => (
        <span>
          {task === "current" ? (r.current_task ?? r.home_task ?? "—") : (taskLabel[task] ?? task)}
          {task === "current" && taskOf(r) && !keys.has((r.current_task ?? r.home_task ?? "").replace(/\s+/g, "_")) && (
            <span className="muted ap-loc"> (numbers: {taskLabel[taskOf(r)!]})</span>
          )}
          {r.location && <span className="muted ap-loc"> · {r.location}</span>}
        </span>
      ),
    },
    {
      key: "units",
      label: "Units · h",
      num: true,
      value: (r) => r.this_shift[taskOf(r) ?? ""]?.units ?? null,
      render: (r) => {
        const x = r.this_shift[taskOf(r) ?? ""];
        return x ? `${x.units.toLocaleString()} · ${x.hours}h` : "—";
      },
    },
    { key: "uph", label: "UPH now", num: true, value: (r) => r.this_shift[taskOf(r) ?? ""]?.uph ?? null },
    { key: "hist", label: "UPH history", num: true, value: (r) => r.history[taskOf(r) ?? ""]?.uph ?? null },
    {
      key: "vs_hist",
      label: "vs own",
      value: (r) => r.vs_history[taskOf(r) ?? ""] ?? null,
      render: (r) => <Ratio v={r.vs_history[taskOf(r) ?? ""]} />,
    },
    {
      key: "vs_station",
      label: "vs station",
      value: (r) => {
        const t = taskOf(r) ?? "";
        const u = r.this_shift[t]?.uph;
        const avg = d.station_avg_uph[t];
        return u != null && avg ? u / avg : null;
      },
      render: (r) => {
        const t = taskOf(r) ?? "";
        const u = r.this_shift[t]?.uph;
        const avg = d.station_avg_uph[t];
        return <Ratio v={u != null && avg ? u / avg : null} />;
      },
    },
    { key: "best", label: "Best task", value: (r) => r.best_task ?? "—", render: (r) => <span title={`${r.history_shifts} shift(s) on record`}>{r.best_task ?? "—"}</span> },
  ];

  return (
    <div className="stack">
      <div className="ap-governance" role="note" data-testid="perf-governance">
        <strong>How this may be used.</strong> {d.governance}{" "}
        <span className="muted">Provenance: {d.provenance}.</span>
      </div>
      <StatRow>
        {STATUSES.map((s) => (
          <button
            key={s.key}
            className={`mini-stat ap-count${status === s.key ? " ap-count--on" : ""}`}
            aria-pressed={status === s.key}
            onClick={() => setStatus(status === s.key ? "all" : s.key)}
            data-testid={`count-${s.key}`}
          >
            <div className="mini-stat__label">{s.label}</div>
            <div className="mini-stat__value tabular">{d.status_counts[s.key] ?? 0}</div>
          </button>
        ))}
      </StatRow>
      <Card title="Station average UPH (this shift)">
        <div className="ap-avg">
          {d.tasks.map((t) => (
            <span key={t.key}>
              {t.label}: <strong className="tabular">{d.station_avg_uph[t.key]?.toLocaleString() ?? "—"}</strong>
            </span>
          ))}
        </div>
      </Card>
      <div className="toolbar-inline">
        <label className="ap-filter">
          Status
          <select value={status} onChange={(e) => setStatus(e.target.value)} aria-label="Filter by status" data-testid="perf-status-filter">
            <option value="all">All</option>
            {STATUSES.map((s) => (
              <option key={s.key} value={s.key}>
                {s.label}
              </option>
            ))}
          </select>
        </label>
        <label className="ap-filter">
          Task
          <select value={task} onChange={(e) => setTask(e.target.value)} aria-label="Filter by task" data-testid="perf-task-filter">
            <option value="current">Current task</option>
            {d.tasks.map((t) => (
              <option key={t.key} value={t.key}>
                {t.label}
              </option>
            ))}
          </select>
        </label>
        <span className="muted ap-legend">
          <span aria-hidden>▲</span> ≥105% · <span aria-hidden>●</span> 95–105% · <span aria-hidden>▼</span> below 95% of the baseline. Click a row for their
          previous shifts.
        </span>
      </div>
      <div className={selected ? "ap-split" : undefined}>
        <Card title={`Associates (${rows.length})`}>
          <DataTable
            testId="perf-table"
            columns={cols}
            rows={rows}
            rowKey={(r) => r.associate}
            onRowClick={(r) => setSelected(r.associate === selected ? null : r.associate)}
            selectedKey={selected}
            maxHeight={620}
            empty="No associates match these filters."
          />
        </Card>
        {selected && <Detail login={selected} onClose={() => setSelected(null)} labels={taskLabel} />}
      </div>
    </div>
  );
}

function Detail({ login, onClose, labels }: { login: string; onClose: () => void; labels: Record<string, string> }) {
  const q = useAssociateDetail(login);
  return (
    <Card
      title={<span className="tabular">{login} — previous shifts</span>}
      actions={
        <button className="button button--sm" onClick={onClose} aria-label="Close shift history">
          Close
        </button>
      }
    >
      {q.isLoading ? (
        <p className="muted">Loading…</p>
      ) : q.error ? (
        <p className="muted">{errText(q.error)}</p>
      ) : q.data ? (
        <div className="stack" data-testid="perf-detail">
          <DataTable
            testId="perf-shifts"
            columns={[
              { key: "days_ago", label: "When", value: (x) => x.days_ago, render: (x) => (x.days_ago === 1 ? "yesterday" : `${x.days_ago} days ago`) },
              { key: "task_label", label: "Task" },
              { key: "hours", label: "Hours", num: true },
              { key: "units", label: "Units", num: true },
              { key: "uph", label: "UPH", num: true, value: (x) => x.uph ?? "—" },
            ]}
            rows={q.data.shifts}
            rowKey={(x) => String(x.shift)}
            maxHeight={320}
            empty="No previous shifts on record."
          />
          <div>
            <h3 className="page-section-title">By task (history)</h3>
            <ul className="ap-bytask">
              {Object.entries(q.data.by_task).map(([k, v]) => (
                <li key={k}>
                  <span>{labels[k] ?? k}</span>
                  <span className="muted tabular">
                    {v.shifts} shift(s) · {v.hours} h · <strong>{v.uph ?? "—"}</strong> UPH
                  </span>
                </li>
              ))}
            </ul>
          </div>
          <p className="muted ap-note">Synthetic, display-only history — for deployment suggestions, never ranking.</p>
        </div>
      ) : null}
    </Card>
  );
}
