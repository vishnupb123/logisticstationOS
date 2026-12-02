// Sort Overview v2.1 pieces: the induct ↔ stow flow-balance card with its
// owner-described levers (load more smalls / slow loaders / stop a belt as the
// last resort, behind a confirm), and one PPH-performance card per active
// induct belt (% of benchmark on a 0–150% bar, quality chips, fast start).
// Every lever acts on the simulated twin only and is logged.
import { useEffect, useRef, useState } from "react";
import { type LiveState, useStationAction } from "../../api/runtime";
import type { FlowBalance, InductArea, PackageSize } from "../../api/runtimeV2";
import { Card } from "../../components/Card";
import { DataUpdated } from "../../components/DataUpdated";
import { ActButton, Pill, Stat, StatRow } from "../../components/live";
import "./SortFlow.css";

const SIZE_LABEL: Record<PackageSize, string> = {
  EXTRA_SMALL: "Extra small",
  SMALL: "Small",
  MEDIUM: "Medium",
  LARGE: "Large",
  HEAVY_BULKY_NON_CON: "Heavy / bulky (NC)",
};

const ACTION_LABEL: Record<string, string> = {
  smalls_first: "Load more smalls",
  regular_mix: "Regular mix",
  slow_loaders: "Slow loaders",
  normal_pace: "Normal pace",
  pause_belt: "Belt stopped",
};

function wipState(f: FlowBalance): "below" | "in" | "above" {
  if (f.stow_wip < f.band[0]) return "below";
  if (f.stow_wip > f.band[1]) return "above";
  return "in";
}

export function FlowBalanceCard({ s }: { s: LiveState }) {
  const f = s.views.induct_v2.flow;
  const areas = s.views.induct_v2.areas;
  const ratio = s.snapshot.metrics.flow_balance?.value ?? (f.stow_fph ? f.induct_fph / f.stow_fph : null);
  const ws = wipState(f);
  const [pausing, setPausing] = useState(false);
  const slowed = f.pace < 1;
  const sizes = (Object.keys(SIZE_LABEL) as PackageSize[]).filter((k) => k in f.queue_by_size);
  const queueTotal = sizes.reduce((a, k) => a + (f.queue_by_size[k] ?? 0), 0);
  return (
    <Card title="Flow balance — induct vs. stow">
      <div data-testid="flow-balance">
        <StatRow>
          <Stat label="Induct FPH" value={f.induct_fph.toLocaleString()} />
          <Stat label="Stow FPH" value={f.stow_fph.toLocaleString()} />
          <Stat
            label="Balance (induct ÷ stow)"
            value={ratio === null ? "—" : ratio.toFixed(2)}
            sub={ratio === null ? undefined : ratio > 1.05 ? "induct outrunning stow" : ratio < 0.95 ? "stow outrunning induct" : "balanced"}
          />
          <Stat
            label="Stow WIP"
            value={`${f.stow_wip.toFixed(1)} min`}
            sub={
              <span data-testid="flow-wip-state">
                band {f.band[0]}–{f.band[1]} · {ws === "in" ? "in band" : ws === "below" ? <span className="late">below band</span> : <span className="late">above band</span>}
              </span>
            }
          />
          <Stat label="Loader mix" value={f.mix === "smalls" ? "Smalls first" : "Regular"} sub={`${f.smalls_waiting.toLocaleString()} smalls waiting`} />
          <Stat label="Loader pace" value={slowed ? `Slowed ×${f.pace.toFixed(2)}` : "Normal"} />
        </StatRow>
        <p className="flow-hint" data-testid="flow-hint">
          {ws === "below"
            ? "Induct is running below stow (WIP under the band): ask the loaders to load more smalls."
            : ws === "above"
              ? "Stow can't keep up (WIP above the band): ask the loaders to slow down. Stopping a belt is the last resort — it costs induct time downstream."
              : "Stow WIP is inside the band. Return to the regular mix and normal pace once a lever has done its job."}
        </p>
        <div className="toolbar-inline flow-levers">
          {f.mix === "smalls" ? (
            <ActButton action={{ kind: "induct_mix", target: "regular" }} label="Back to regular mix" testId="flow-mix-regular" />
          ) : (
            <ActButton action={{ kind: "induct_mix", target: "smalls" }} label="Load more smalls" variant={ws === "below" ? "primary" : "default"} testId="flow-mix-smalls" />
          )}
          {slowed ? (
            <ActButton action={{ kind: "pace_induct", target: "normal" }} label="Normal loader pace" testId="flow-pace-normal" />
          ) : (
            <ActButton action={{ kind: "pace_induct", target: "slow" }} label="Slow loaders down" variant={ws === "above" ? "primary" : "default"} testId="flow-pace-slow" />
          )}
          <button className="button button--sm button--danger" onClick={() => setPausing(true)} data-testid="flow-pause-open">
            Stop a belt…
          </button>
        </div>
        <div className="flow-cols">
          <div>
            <h3 className="page-section-title">Induct queue by size ({queueTotal.toLocaleString()})</h3>
            <table className="ladder" data-testid="flow-queue">
              <tbody>
                {sizes.map((k) => {
                  const v = f.queue_by_size[k] ?? 0;
                  return (
                    <tr key={k}>
                      <td>{SIZE_LABEL[k]}</td>
                      <td className="flow-qbar-cell" aria-hidden>
                        <div className="flow-qbar" style={{ width: `${queueTotal ? (v / queueTotal) * 100 : 0}%` }} />
                      </td>
                      <td className="num tabular">{v.toLocaleString()}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          <div>
            <h3 className="page-section-title">Flow levers today ({f.actions.length})</h3>
            {f.actions.length === 0 ? (
              <p className="muted" style={{ fontSize: 13 }}>
                No flow levers used yet.
              </p>
            ) : (
              <ul className="flow-log" data-testid="flow-log">
                {f.actions
                  .slice(-6)
                  .reverse()
                  .map((a, i) => (
                    <li key={i}>
                      <span className="tabular muted">{a.clock}</span> <strong>{ACTION_LABEL[a.action] ?? a.action.replace(/_/g, " ")}</strong>{" "}
                      <span className="muted">
                        {a.detail} · WIP {a.wip.toFixed(1)} min
                      </span>
                    </li>
                  ))}
              </ul>
            )}
          </div>
        </div>
        <DataUpdated clock={s.snapshot.clock} />
      </div>
      {pausing && <PauseBeltDialog areas={areas} onClose={() => setPausing(false)} />}
    </Card>
  );
}

function PauseBeltDialog({ areas, onClose }: { areas: InductArea[]; onClose: () => void }) {
  // the backend addresses a belt by its line number (`line_index`; NC1 included)
  const running = areas
    .map((a, i) => ({ a, idx: a.line_index ?? i + 1 }))
    .filter((x) => x.a.status === "Running");
  const [belt, setBelt] = useState<number | null>(running[running.length - 1]?.idx ?? null);
  const [minutes, setMinutes] = useState(15);
  const act = useStationAction();
  const [effect, setEffect] = useState<string | null>(null);
  const ref = useRef<HTMLDivElement>(null);
  const close = useRef(onClose);
  useEffect(() => {
    close.current = onClose;
  });
  useEffect(() => {
    ref.current?.focus();
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") close.current();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);
  const name = running.find((x) => x.idx === belt)?.a.line ?? "—";
  return (
    <div className="v2-drawer__scrim confirm-scrim" onClick={onClose}>
      <div
        ref={ref}
        className="confirm-dialog"
        role="dialog"
        aria-modal="true"
        aria-labelledby="pause-belt-title"
        tabIndex={-1}
        data-testid="pause-belt-dialog"
        onClick={(e) => e.stopPropagation()}
      >
        <h2 id="pause-belt-title">Stop an induct belt?</h2>
        <p>
          Stopping a belt is the <strong>last resort</strong> when stow can't keep up. It is logged as a downtime stop (raises
          induct downtime DPMO and lost hours), adds a restart ramp on top of the stop, and the volume it would have inducted has
          to be made up later — which can push work past induct end and hurt pick, stage and departure downstream. Try loading
          more smalls or slowing the loaders first.
        </p>
        {running.length === 0 ? (
          <p className="muted">No belt is running.</p>
        ) : (
          <div className="confirm-fields">
            <label>
              Belt
              <select value={belt ?? ""} onChange={(e) => setBelt(Number(e.target.value))} data-testid="pause-belt-line">
                {running.map(({ a, idx }) => (
                  <option key={a.line} value={idx}>
                    {a.line} · {a.type}
                  </option>
                ))}
              </select>
            </label>
            <label>
              Minutes
              <select value={minutes} onChange={(e) => setMinutes(Number(e.target.value))} data-testid="pause-belt-minutes">
                {[5, 10, 15, 20, 30].map((m) => (
                  <option key={m} value={m}>
                    {m} min
                  </option>
                ))}
              </select>
            </label>
          </div>
        )}
        {effect && (
          <p className="act__effect" role="status" data-testid="pause-belt-effect">
            {effect}
          </p>
        )}
        <div className="confirm-actions">
          <button className="button button--sm" onClick={onClose}>
            {effect ? "Close" : "Cancel"}
          </button>
          {!effect && (
            <button
              className="button button--sm button--danger"
              disabled={belt === null || act.isPending}
              data-testid="pause-belt-confirm"
              onClick={() =>
                act.mutate(
                  { kind: "pause_belt", target: String(belt), amount: minutes },
                  { onSuccess: (r) => setEffect(r.floor ? `${r.effect} → mark done in Work Items once done on the floor` : r.effect), onError: (e) => setEffect(String(e.message)) },
                )
              }
            >
              {act.isPending ? "…" : `Stop ${name} for ${minutes} min`}
            </button>
          )}
        </div>
      </div>
    </div>
  );
}

const SCALE_MAX = 1.5;

function fastStartText(a: InductArea): string {
  const fs = a.fast_start;
  if (!fs) return "—";
  if (fs.first_scan === null) return fs.status === "missed" ? "missed · no scan" : "waiting for first scan";
  return `${fs.status} · first scan ${fs.first_scan}${fs.minutes_after_start !== null ? ` (+${fs.minutes_after_start} min)` : ""}`;
}

export function BeltCards({ s }: { s: LiveState }) {
  const areas = s.views.induct_v2.areas;
  const active = areas.filter((a) => a.status !== "Unstaffed");
  return (
    <Card title="Active induct belts — PPH performance">
      <div className="belt-grid" data-testid="belt-cards">
        {active.map((a) => {
          const pct = a.pct_of_benchmark;
          const w = pct === null ? 0 : Math.min(pct, SCALE_MAX) / SCALE_MAX;
          const tone = a.status === "Running" ? "running" : a.status === "Down" ? "down" : "planned";
          return (
            <div key={a.line} className="belt-card" data-testid={`belt-${a.line}`}>
              <div className="belt-card__head">
                <div>
                  <strong>{a.line}</strong> <span className="muted">{a.type === "NC (flexi belt)" ? "Non-conveyable · flexi belt" : `${a.type} line`}</span>
                </div>
                <Pill value={tone} label={a.status === "Down" && a.down_reason ? `${a.status} · ${a.down_reason}` : a.status} />
              </div>
              <div className="belt-card__nums tabular">
                <span className="belt-card__big">{a.actual_pph.toLocaleString()}</span>
                <span className="muted"> PPH vs. benchmark {a.benchmark_pph.toLocaleString()}</span>
              </div>
              <div
                className="belt-bar"
                role="img"
                aria-label={`${a.line}: ${pct === null ? "no data" : `${Math.round(pct * 100)}% of benchmark`}`}
                title={pct === null ? "no data" : `${(pct * 100).toFixed(1)}% of benchmark`}
              >
                <div className="belt-bar__fill" style={{ width: `${w * 100}%` }} />
                <div className="belt-bar__marker" style={{ left: `${(1 / SCALE_MAX) * 100}%` }} />
              </div>
              <div className="belt-bar__axis tabular" aria-hidden>
                <span style={{ left: 0 }}>0%</span>
                <span style={{ left: `${(0.5 / SCALE_MAX) * 100}%` }}>50%</span>
                <span style={{ left: `${(1 / SCALE_MAX) * 100}%` }}>100%</span>
                <span style={{ left: "100%" }}>150%</span>
              </div>
              <div className="belt-card__pct">
                <strong className="tabular">{pct === null ? "—" : `${Math.round(pct * 100)}%`}</strong> of benchmark
                {pct !== null && pct < 0.85 && <span className="cell-tag cell-tag--behind">below benchmark</span>}
              </div>
              <div className="belt-chips">
                <span className="chip">No-read {a.no_read}</span>
                <span className="chip">Multi-read {a.multi_read}</span>
                <span className="chip">Misapplied {a.misapplied_label}</span>
                <span className="chip">Lost {a.lost_hours.toFixed(2)} h</span>
                <span className="chip">DPMO {a.downtime_dpmo.toLocaleString()}</span>
                {a.paused_minutes > 0 && <span className="chip chip--warn">Paused {a.paused_minutes} min</span>}
              </div>
              <div className="belt-card__foot muted">
                Fast start: <span className={a.fast_start?.status === "missed" ? "late" : undefined}>{fastStartText(a)}</span>
                {a.inductor && <> · {a.inductor}</>}
              </div>
            </div>
          );
        })}
      </div>
      <p className="muted" style={{ fontSize: 12 }}>
        Bar: actual PPH as a share of the belt's benchmark on a 0–150% scale; the line marks 100%. NC1 is the non-conveyable
        flexi belt, inducted by hand.
      </p>
      <DataUpdated clock={s.snapshot.clock} />
    </Card>
  );
}
