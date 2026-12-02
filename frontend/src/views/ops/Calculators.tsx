// Calculators (v2.3): the station's planning arithmetic — TPH & headcount,
// pick & stage headcount, and pick & stage progress per wave — pre-filled
// from the live (simulated) day and editable. Every result is computed by the
// backend endpoints (single source of truth), debounced ~300 ms.
import { type ReactNode, useEffect, useState } from "react";
import { clockOf } from "../../api/stationOps";
import {
  type PickHcIn,
  type ProgressIn,
  type Share,
  type TphIn,
  type Wave,
  errText,
  useCalc,
  useCalculatorDefaults,
  v23Api,
} from "../../api/v23";
import { Card } from "../../components/Card";
import { DataTable } from "../../components/DataTable";
import { DataSourceBadge } from "../../components/DataSourceBadge";
import { PageHeader } from "../../components/PageHeader";
import { ErrorState, LoadingState } from "../../components/QueryStates";
import { Stat, StatRow, Tabs } from "../../components/live";
import "./Calculators.css";

const TABS = [
  { key: "tph", label: "TPH & headcount" },
  { key: "pick", label: "Pick & stage headcount" },
  { key: "progress", label: "Pick & stage progress" },
] as const;
type Tab = (typeof TABS)[number]["key"];

function useDebounced<T>(value: T, ms = 300): T {
  const [v, setV] = useState(value);
  useEffect(() => {
    const t = setTimeout(() => setV(value), ms);
    return () => clearTimeout(t);
  }, [value, ms]);
  return v;
}

const n1 = (v: number | null | undefined) => (v === null || v === undefined ? "—" : (Math.round(v * 10) / 10).toLocaleString());

function Num({
  value,
  onChange,
  label,
  step = 1,
  min = 0,
  max,
  suffix,
  testId,
}: {
  value: number;
  onChange: (v: number) => void;
  label: string;
  step?: number;
  min?: number;
  max?: number;
  suffix?: string;
  testId?: string;
}) {
  return (
    <input
      type="number"
      className="calc-num"
      aria-label={label}
      value={Number.isFinite(value) ? value : ""}
      step={step}
      min={min}
      max={max}
      data-testid={testId}
      onChange={(e) => onChange(e.target.value === "" ? Number.NaN : Number(e.target.value))}
      title={suffix}
    />
  );
}

function Field({ label, children, hint }: { label: string; children: ReactNode; hint?: string }) {
  return (
    <label className="calc-field">
      <span className="calc-field__label">{label}</span>
      {children}
      {hint && <span className="calc-field__hint muted">{hint}</span>}
    </label>
  );
}

function Formulas({ f, provenance }: { f: Record<string, string>; provenance: string }) {
  return (
    <div className="calc-formulas" data-testid="calc-formulas">
      <div className="calc-formulas__head">
        <h3 className="page-section-title">How it is calculated</h3>
        <span className="pill pill--neutral calc-prov" data-testid="calc-provenance">
          {provenance}
        </span>
      </div>
      <dl>
        {Object.entries(f).map(([k, v]) => (
          <div key={k}>
            <dt>{k.replace(/_/g, " ")}</dt>
            <dd>{v}</dd>
          </div>
        ))}
      </dl>
    </div>
  );
}

export function Calculators() {
  const [tab, setTab] = useState<Tab>("tph");
  const q = useCalculatorDefaults();
  return (
    <div>
      <PageHeader eyebrow="Plan" title="Calculators" badges={<DataSourceBadge kind="simulated" />}>
        The planning arithmetic behind tonight's labour: throughput per hour and headcount, pick & stage heads, and
        whether each wave can be picked and staged in time. Pre-filled from the live simulated day — change any value to
        ask “what if”.
      </PageHeader>
      <Tabs tabs={TABS} value={tab} onChange={(t) => setTab(t as Tab)} />
      {q.isLoading ? (
        <LoadingState />
      ) : q.error ? (
        <ErrorState error={q.error} />
      ) : q.data ? (
        <div className="stack">
          <p className="muted calc-note">{q.data.note}</p>
          {tab === "tph" ? (
            <TphTab defaults={q.data.tph} />
          ) : tab === "pick" ? (
            <PickTab defaults={q.data.pick_hc} rctObserved={q.data.rct_observed} />
          ) : (
            <ProgressTab waves={q.data.progress} rct={q.data.pick_hc.rct_minutes} rctObserved={q.data.rct_observed} />
          )}
        </div>
      ) : null}
    </div>
  );
}

// ------------------------------------------------------------------ TPH & headcount

function TphTab({ defaults }: { defaults: TphIn }) {
  const [edited, setEdited] = useState<TphIn | null>(null);
  const form = edited ?? defaults;
  const set = (patch: Partial<TphIn>) => setEdited({ ...form, ...patch });
  const input = useDebounced(form);
  const r = useCalc("tph", v23Api.tph, input);
  const out = r.data;

  return (
    <div className="stack" data-testid="calc-tph">
      <div className="toolbar-inline">
        <button className="button button--sm" onClick={() => setEdited(null)} disabled={!edited} data-testid="calc-reset">
          Reset to today's numbers
        </button>
        {edited && <span className="muted calc-edited">Edited — not today's numbers</span>}
        {r.isFetching && <span className="muted calc-edited">calculating…</span>}
      </div>
      <div className="grid-2">
        <Card title="Volume & window">
          <div className="calc-fields">
            <Field label="Volume (packages)">
              <Num label="Volume" value={form.volume} step={100} onChange={(v) => set({ volume: v })} testId="tph-volume" />
            </Field>
            <Field label="Sort window (h)">
              <Num label="Sort window hours" value={form.sort_window_hours} step={0.5} onChange={(v) => set({ sort_window_hours: v })} />
            </Field>
            <Field label="Automated share (%)" hint="of volume on automated lines">
              <Num
                label="Automated share percent"
                value={Math.round(form.automated_share * 1000) / 10}
                max={100}
                onChange={(v) => set({ automated_share: v / 100 })}
              />
            </Field>
            <Field label="VET (+) / VTO (−) hours">
              <Num label="VET VTO hours" value={form.vet_vto_hours} min={-1000} step={1} onChange={(v) => set({ vet_vto_hours: v })} />
            </Field>
          </div>
          <h3 className="page-section-title">Targets (TPH)</h3>
          <div className="calc-fields">
            {Object.entries(form.targets).map(([name, v]) => (
              <Field key={name} label={name}>
                <Num label={`Target ${name}`} value={v} onChange={(x) => set({ targets: { ...form.targets, [name]: x } })} />
              </Field>
            ))}
          </div>
        </Card>
        <Card title="Task rates">
          <div className="table-scroll">
            <table className="calc-table">
              <thead>
                <tr>
                  <th>Task</th>
                  <th className="num">Rate (pkg/h)</th>
                  <th>Share of volume</th>
                </tr>
              </thead>
              <tbody>
                {form.tasks.map((t, i) => (
                  <tr key={t.task}>
                    <td>{t.task}</td>
                    <td className="num">
                      <Num
                        label={`${t.task} rate`}
                        value={t.rate}
                        step={10}
                        onChange={(v) => set({ tasks: form.tasks.map((x, j) => (j === i ? { ...x, rate: v } : x)) })}
                      />
                    </td>
                    <td>
                      <select
                        aria-label={`${t.task} share`}
                        value={t.share}
                        onChange={(e) => set({ tasks: form.tasks.map((x, j) => (j === i ? { ...x, share: e.target.value as Share } : x)) })}
                      >
                        <option value="all">All volume</option>
                        <option value="automated">Automated share</option>
                        <option value="manual">Manual share</option>
                      </select>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Card>
      </div>
      <Card title="Staff hours">
        <div className="table-scroll">
          <table className="calc-table">
            <thead>
              <tr>
                <th>Group</th>
                <th className="num">Staff</th>
                <th className="num">Hours each</th>
                <th>Direct</th>
                <th className="num">Hours</th>
              </tr>
            </thead>
            <tbody>
              {form.staff.map((g, i) => {
                const upd = (patch: Partial<typeof g>) => set({ staff: form.staff.map((x, j) => (j === i ? { ...x, ...patch } : x)) });
                return (
                  <tr key={g.group}>
                    <td>{g.group}</td>
                    <td className="num">
                      <Num label={`${g.group} staff`} value={g.staff} onChange={(v) => upd({ staff: v })} />
                    </td>
                    <td className="num">
                      <Num label={`${g.group} hours each`} value={g.hours_each} step={0.5} onChange={(v) => upd({ hours_each: v })} />
                    </td>
                    <td>
                      <input type="checkbox" aria-label={`${g.group} direct`} checked={g.direct} onChange={(e) => upd({ direct: e.target.checked })} />
                    </td>
                    <td className="num tabular">{n1(out?.staff[i]?.hours)}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </Card>
      {r.error && (
        <p className="calc-error" role="alert" data-testid="calc-error">
          ✕ {errText(r.error)}
        </p>
      )}
      {out && (
        <>
          <StatRow>
            <Stat label="TPH" value={<span data-testid="tph-value">{n1(out.tph)}</span>} sub="volume ÷ total hours" />
            <Stat label="SPH" value={n1(out.sph)} sub="volume ÷ direct hours" />
            <Stat label="Total hours" value={n1(out.total_hours)} sub={`incl. ${n1(out.vet_vto_hours)} VET/VTO`} />
            <Stat label="Direct hours" value={n1(out.direct_hours)} />
            <Stat label="Sort heads needed" value={out.sort_hc_required} sub="sum of rounded-up HC" />
          </StatRow>
          <div className="stack">
            <Card title="Headcount per task">
              <DataTable
                testId="tph-tasks"
                columns={[
                  { key: "task", label: "Task" },
                  { key: "share", label: "Share" },
                  { key: "volume", label: "Volume", num: true, value: (x) => x.volume.toLocaleString() },
                  { key: "rate", label: "Rate", num: true },
                  { key: "hc", label: "HC (exact)", num: true, value: (x) => x.hc.toFixed(2) },
                  { key: "hc_required", label: "HC (rounded up)", num: true },
                ]}
                rows={out.tasks}
                rowKey={(x) => x.task}
              />
            </Card>
            <Card title="Hours to bridge per target">
              <DataTable
                testId="tph-targets"
                columns={[
                  { key: "name", label: "Target" },
                  { key: "tph", label: "TPH", num: true },
                  { key: "hours_to_bridge", label: "Hours to bridge", num: true, value: (x) => n1(x.hours_to_bridge) },
                  {
                    key: "meaning",
                    label: "Meaning",
                    render: (x) => (
                      <span>
                        <span className={`pill pill--${x.met ? "good" : "warn"} calc-met`}>
                          <span aria-hidden>{x.met ? "✓" : "▲"}</span> {x.met ? "met" : "not met"}
                        </span>{" "}
                        {x.meaning}
                      </span>
                    ),
                  },
                ]}
                rows={out.targets}
                rowKey={(x) => x.name}
              />
            </Card>
          </div>
          <Formulas f={out.formulas} provenance={out.provenance} />
        </>
      )}
    </div>
  );
}

// ------------------------------------------------------------------ pick & stage headcount

function PickTab({ defaults, rctObserved }: { defaults: PickHcIn; rctObserved: boolean }) {
  const [edited, setEdited] = useState<PickHcIn | null>(null);
  const form = edited ?? defaults;
  const set = (patch: Partial<PickHcIn>) => setEdited({ ...form, ...patch });
  const input = useDebounced(form);
  const r = useCalc("pick-hc", v23Api.pickHc, input);
  const out = r.data;
  return (
    <div className="stack" data-testid="calc-pick">
      <div className="toolbar-inline">
        <button className="button button--sm" onClick={() => setEdited(null)} disabled={!edited}>
          Reset to today's numbers
        </button>
      </div>
      <Card title="Inputs">
        <div className="calc-fields">
          <Field label="Volume (packages)">
            <Num label="Pick volume" value={form.volume} step={100} onChange={(v) => set({ volume: v })} />
          </Field>
          <Field label="Routes">
            <Num label="Routes" value={form.routes} onChange={(v) => set({ routes: v })} />
          </Field>
          <Field label="Route cycle time (min)" hint={rctObserved ? "observed today" : "default — not yet observed today"}>
            <Num label="Route cycle time" value={form.rct_minutes} step={0.5} onChange={(v) => set({ rct_minutes: v })} />
          </Field>
          <Field label="Pick window (min)">
            <Num label="Pick window minutes" value={form.pick_window_minutes} step={5} onChange={(v) => set({ pick_window_minutes: v })} />
          </Field>
          <Field label="Traffic controllers">
            <Num label="Traffic controllers" value={form.traffic_controllers} onChange={(v) => set({ traffic_controllers: v })} />
          </Field>
          <Field label="On site">
            <Num label="On site" value={form.on_site} onChange={(v) => set({ on_site: v })} testId="pick-on-site" />
          </Field>
        </div>
      </Card>
      {r.error && (
        <p className="calc-error" role="alert">
          ✕ {errText(r.error)}
        </p>
      )}
      {out && (
        <>
          <StatRow>
            <Stat label="SPR" value={n1(out.spr)} sub="packages per route" />
            <Stat label="Pick heads" value={out.pick_heads_required} sub={`exact ${n1(out.pick_heads)}`} />
            <Stat label="Traffic controllers" value={out.traffic_controllers} />
            <Stat label="Total heads needed" value={out.total_heads_required} />
            <Stat label="On site" value={out.on_site} sub={`gap ${out.gap > 0 ? "+" : ""}${out.gap}`} />
          </StatRow>
          <p
            className={`pill pill--${out.gap < 0 ? "bad" : out.gap > 0 ? "info" : "good"} calc-advice`}
            data-testid="pick-advice"
          >
            <span aria-hidden>{out.gap < 0 ? "▲" : out.gap > 0 ? "▽" : "✓"}</span> {out.advice}
          </p>
          <Formulas f={out.formulas} provenance={out.provenance} />
        </>
      )}
    </div>
  );
}

// ------------------------------------------------------------------ pick & stage progress

function ProgressTab({ waves, rct, rctObserved }: { waves: Wave[]; rct: number; rctObserved: boolean }) {
  const first = waves.find((w) => !w.done) ?? waves[0];
  const [form, setForm] = useState<ProgressIn>(
    first?.inputs ?? { staging_hc: 10, minutes_remaining: 60, pick_lists: 20, rct_minutes: rct },
  );
  const set = (patch: Partial<ProgressIn>) => setForm({ ...form, ...patch });
  const input = useDebounced(form);
  const r = useCalc("pick-progress", v23Api.pickProgress, input);
  const out = r.data;
  return (
    <div className="stack" data-testid="calc-progress">
      <Card title="Per wave — live day">
        <p className="muted" style={{ marginTop: 0 }}>
          Staging heads, minutes left to each wave's stage-by and pick lists left come from the live simulated day; route
          cycle time (RCT) {rctObserved ? "is observed today" : "is a default until it is observed"}. Capacity, required and
          diff are in associate-minutes; HC = staging heads, Lists = pick lists left, Heads = heads needed. At-risk waves
          are highlighted.
        </p>
        <DataTable
          testId="progress-waves"
          columns={[
            { key: "wave", label: "Wave", value: (w) => w.wave + 1, render: (w) => <span>Wave {w.wave + 1}{w.done && <span className="muted"> · done</span>}</span> },
            { key: "stage_by", label: "Stage by", value: (w) => w.stage_by_minute, render: (w) => <span className="tabular">{clockOf(w.stage_by_minute)}</span> },
            { key: "routes", label: "Routes", num: true, value: (w) => `${w.routes_left_in_wave}/${w.routes}` },
            { key: "staging_hc", label: "HC", num: true, value: (w) => w.inputs.staging_hc },
            { key: "minutes", label: "Min left", num: true, value: (w) => n1(w.inputs.minutes_remaining) },
            { key: "lists", label: "Lists", num: true, value: (w) => w.inputs.pick_lists },
            { key: "rct", label: "RCT", num: true, value: (w) => n1(w.inputs.rct_minutes) },
            { key: "capacity", label: "Capacity", num: true, value: (w) => n1(w.capacity_minutes) },
            { key: "required", label: "Required", num: true, value: (w) => n1(w.required_minutes) },
            { key: "difference", label: "Diff", num: true, value: (w) => n1(w.difference_minutes) },
            {
              key: "at_risk",
              label: "At risk",
              value: (w) => (w.at_risk ? 1 : 0),
              render: (w) =>
                w.at_risk ? (
                  <span className="pill pill--bad">
                    <span aria-hidden>▲</span> AT RISK
                  </span>
                ) : (
                  <span className="pill pill--good">
                    <span aria-hidden>✓</span> no
                  </span>
                ),
            },
            { key: "routes_at_risk", label: "Rts at risk", num: true },
            { key: "routes_ahead", label: "Ahead", num: true, value: (w) => n1(w.routes_ahead) },
            { key: "heads_needed", label: "Heads", num: true },
          ]}
          rows={waves}
          rowKey={(w) => String(w.wave)}
          rowClass={(w) => (w.at_risk ? "row-risk" : w.difference_minutes < w.inputs.rct_minutes * 2 && !w.done ? "row-warn" : undefined)}
          empty="No waves planned yet."
        />
        {waves[0] && <Formulas f={waves[0].formulas} provenance={waves[0].provenance} />}
      </Card>
      <Card title="One-off calculation">
        <div className="calc-fields">
          <Field label="Staging heads">
            <Num label="Staging heads" value={form.staging_hc} onChange={(v) => set({ staging_hc: v })} testId="prog-hc" />
          </Field>
          <Field label="Minutes remaining">
            <Num label="Minutes remaining" value={form.minutes_remaining} step={5} onChange={(v) => set({ minutes_remaining: v })} />
          </Field>
          <Field label="Pick lists remaining">
            <Num label="Pick lists remaining" value={form.pick_lists} onChange={(v) => set({ pick_lists: v })} />
          </Field>
          <Field label="Route cycle time (min)">
            <Num label="Progress route cycle time" value={form.rct_minutes} step={0.5} onChange={(v) => set({ rct_minutes: v })} />
          </Field>
        </div>
        {r.error && (
          <p className="calc-error" role="alert" data-testid="prog-error">
            ✕ {errText(r.error)}
          </p>
        )}
        {out && (
          <StatRow>
            <Stat label="Capacity (min)" value={n1(out.capacity_minutes)} />
            <Stat label="Required (min)" value={n1(out.required_minutes)} />
            <Stat
              label="Difference"
              value={n1(out.difference_minutes)}
              sub={
                out.at_risk ? (
                  <span className="late" data-testid="prog-at-risk">
                    ▲ AT RISK · {out.routes_at_risk} route(s)
                  </span>
                ) : (
                  <span data-testid="prog-at-risk">✓ {n1(out.routes_ahead)} route(s) ahead</span>
                )
              }
            />
            <Stat label="Heads needed" value={out.heads_needed} />
          </StatRow>
        )}
      </Card>
    </div>
  );
}
