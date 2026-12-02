// v2.3 "who does what": every action kind has exactly one class — auto
// (agents do it alone), system (a person approves a plan/system change, then
// it is applied) or floor (physical: approving only issues an instruction;
// the record changes when a supervisor marks it done on the floor, and
// StationOS then checks whether the expected effect showed in the data).
import { Link } from "react-router-dom";
import { type ActionClass, CLASS_META, type FloorTask, type FloorTasksView, useActionPolicy, useFloorDone } from "../api/v23";
import { errText } from "../api/v23";
import "./WhoDoesWhat.css";

export function ActionClassChip({ cls, compact = false }: { cls: ActionClass | undefined; compact?: boolean }) {
  if (!cls) return null;
  const m = CLASS_META[cls];
  return (
    <span className={`acls acls--${cls} pill pill--${m.tone}`} title={m.blurb} data-testid={`class-chip-${cls}`}>
      <span aria-hidden>{m.icon}</span> {compact ? m.short : m.label}
    </span>
  );
}

/** Legend: the static action policy grouped by class. */
export function WhoDoesWhat() {
  const q = useActionPolicy();
  if (q.isLoading) return <p className="muted">Loading the action policy…</p>;
  if (q.error) return <p className="muted">Action policy unavailable: {errText(q.error)}</p>;
  const rows = q.data ?? [];
  return (
    <div className="wdw" data-testid="who-does-what">
      {(["auto", "system", "floor"] as const).map((cls) => {
        const items = rows.filter((p) => p.class === cls);
        return (
          <section key={cls} className="wdw__col" data-testid={`wdw-${cls}`}>
            <header className="wdw__head">
              <ActionClassChip cls={cls} />
              <span className="muted tabular">{items.length}</span>
            </header>
            <p className="wdw__blurb">{CLASS_META[cls].blurb}</p>
            <ul className="wdw__list">
              {items.map((p) => (
                <li key={p.kind} title={p.steps ?? undefined}>
                  <span>{p.label}</span>
                  <span className="muted wdw__sys">{p.system}</span>
                </li>
              ))}
            </ul>
          </section>
        );
      })}
    </div>
  );
}

function fmt(v: number | null | undefined): string {
  if (v === null || v === undefined) return "—";
  if (v >= 999) return "no flow";
  return Math.abs(v) >= 100 ? Math.round(v).toLocaleString() : String(Math.round(v * 10) / 10);
}

/** The observation 15 min after "done on the floor". */
function verifyText(t: FloorTask): string | null {
  const v = t.verify;
  if (t.status === "expired") return "Not done — expired, nothing changed";
  if (t.status !== "done") return null;
  if (!v) return "Done on the floor — no automatic check for this instruction";
  if (v.result === "waiting") return `Checking at ${v.check_clock} (${v.label} now ${fmt(v.before)})`;
  if (v.result === "seen") return `Effect seen: ${v.label} ${fmt(v.before)} → ${fmt(v.after)}`;
  if (v.result === "inconclusive")
    return `Can't tell: no stow flow at the check (break or drain) — ${v.label} ${fmt(v.before)} → ${fmt(v.after)}`;
  return `Not seen: ${v.label} ${fmt(v.before)} → ${fmt(v.after)}`;
}

function verifyTone(t: FloorTask): string {
  if (t.status === "expired") return "bad";
  if (t.verify?.result === "seen") return "good";
  if (t.verify?.result === "not_seen") return "warn";
  return "neutral";
}

export function FloorDoneButton({ id, small = true }: { id: string; small?: boolean }) {
  const m = useFloorDone();
  return (
    <span className="act">
      <button
        className={`button button--primary${small ? " button--sm" : ""}`}
        disabled={m.isPending}
        onClick={() => m.mutate(id)}
        data-testid={`floor-done-${id}`}
      >
        {m.isPending ? "…" : "Done on floor"}
      </button>
      {m.error && <span className="act__effect act__effect--noop">{errText(m.error)}</span>}
    </span>
  );
}

function TaskRow({ t, showSteps }: { t: FloorTask; showSteps: boolean }) {
  const vt = verifyText(t);
  return (
    <li className={`ftask ftask--${t.status}`} data-testid={`floor-task-${t.id}`}>
      <div className="ftask__main">
        <div className="ftask__head">
          <span className="tabular muted">{t.id}</span>
          <strong>{t.title}</strong>
          {t.where && <span className="muted">· {t.where}</span>}
        </div>
        {showSteps && t.steps && <div className="ftask__steps">{t.steps}</div>}
        <div className="ftask__meta muted">
          {t.requested_by} · issued {t.created_clock}
          {t.done_clock ? ` · done ${t.done_clock}${t.done_by ? ` by ${t.done_by}` : ""}` : ""}
        </div>
        {t.effect && t.status === "done" && <div className="ftask__meta muted">Record: {t.effect}</div>}
      </div>
      <div className="ftask__side">
        {t.status === "to_do" ? (
          <FloorDoneButton id={t.id} />
        ) : (
          vt && (
            <span className={`pill pill--${verifyTone(t)} ftask__verify`} data-testid={`floor-verify-${t.id}`}>
              {vt}
            </span>
          )
        )}
      </div>
    </li>
  );
}

/** Full floor-instructions panel: to do / done (with the check) / expired. */
export function FloorTasksPanel({ view, limit, compact = false }: { view: FloorTasksView; limit?: number; compact?: boolean }) {
  const todo = view.items.filter((t) => t.status === "to_do");
  const rest = view.items.filter((t) => t.status !== "to_do");
  const sm = view.summary;
  if (compact) {
    return (
      <div data-testid="floor-tasks-compact">
        <p className="muted ftask__summary">
          <strong className="tabular">{sm.to_do}</strong> to do · {sm.done} done ({sm.effect_seen} effect seen, {sm.effect_not_seen} not seen) ·{" "}
          {sm.expired} expired
        </p>
        {todo.length === 0 ? (
          <p className="muted">No floor instructions waiting.</p>
        ) : (
          <ul className="ftask-list">
            {todo.slice(0, limit ?? 3).map((t) => (
              <TaskRow key={t.id} t={t} showSteps={false} />
            ))}
          </ul>
        )}
      </div>
    );
  }
  return (
    <div className="stack" data-testid="floor-tasks">
      <p className="muted ftask__summary">
        A floor instruction must be marked done within {view.sla_minutes} min or it expires (nothing changes). Once done,
        StationOS checks the data {view.verify_after_minutes} min later — an observation, not a guarantee.
      </p>
      <div>
        <h3 className="page-section-title">To do ({todo.length})</h3>
        {todo.length === 0 ? (
          <p className="muted">Nothing waiting on the floor.</p>
        ) : (
          <ul className="ftask-list" data-testid="floor-tasks-todo">
            {todo.slice(0, limit).map((t) => (
              <TaskRow key={t.id} t={t} showSteps />
            ))}
          </ul>
        )}
      </div>
      {rest.length > 0 && (
        <div>
          <h3 className="page-section-title">
            Done & expired ({rest.length}) · {sm.effect_seen} effect seen · {sm.effect_not_seen} not seen
          </h3>
          <ul className="ftask-list" data-testid="floor-tasks-closed">
            {rest.slice(0, limit).map((t) => (
              <TaskRow key={t.id} t={t} showSteps={false} />
            ))}
          </ul>
        </div>
      )}
      <p className="muted ftask__summary">
        Instructions also appear in <Link to="/work-items">Work Items</Link> as “Do on the floor: …”.
      </p>
    </div>
  );
}
