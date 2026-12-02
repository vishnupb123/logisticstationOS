// PM shift & yard (v2.4): after the night (sort) and morning (dispatch)
// shifts, one PM associate with a supervisor and a manager closes the yard
// side of the day — two-phase GTDR for every truck, unloading tomorrow's
// linehauls that arrive early, re-opening bag locations emptied by pick &
// stage, refilling bags, pallets into the pallet trailer and cardboard into
// the compactor. Whatever isn't finished is handed over. Simulated only.
import { Fragment, useState } from "react";
import { Link } from "react-router-dom";
import { type GtdrRecord, type PmShiftView, type YardTruck, usePmShift } from "../../api/v24";
import { Card } from "../../components/Card";
import { DataSourceBadge } from "../../components/DataSourceBadge";
import { Meter } from "../../components/Meter";
import { PageHeader } from "../../components/PageHeader";
import { ErrorState, LoadingState } from "../../components/QueryStates";
import { Pill, Stat, StatRow } from "../../components/live";
import "./V24.css";

const DUTY_LABEL: Record<string, string> = {
  gtdr: "GTDR (truck checks)",
  unload_next_day: "Unload tomorrow's linehauls",
  reopen_bag_locations: "Re-open bag locations",
  refill_bags: "Refill bags",
  clear_pallets: "Clear pallets",
  load_pallet_trailer: "Load the pallet trailer",
  cardboard: "Cardboard to the compactor",
  skip_swap: "Skip swap",
  pallet_swap: "Pallet trailer swap",
  idle: "Idle",
};
const duty = (k: string | null | undefined) => (k ? (DUTY_LABEL[k] ?? k.replace(/_/g, " ")) : "—");

const DUTIES: { title: string; text: string }[] = [
  {
    title: "GTDR for every truck",
    text: "Two phases each. An arriving truck: the outside phase (gate, door, brake, chocks), then the inside phase. A leaving truck: inside first, then outside.",
  },
  {
    title: "Unload tomorrow's linehauls",
    text: "Some of tomorrow's linehauls arrive today — there is no fixed pattern. Their parcels go to the floor ready for the night shift.",
  },
  { title: "Re-open bag locations", text: "Open new bags in the locations pick & stage emptied, so the night shift can stow." },
  {
    title: "After pick & stage",
    text: "Refill the bag supply per aisle, clear empty pallets into the pallet trailer, and take cardboard to the compactor.",
  },
  {
    title: "Trucks in the yard",
    text: "Tomorrow's linehauls, the pallet truck (drops an empty trailer, takes the loaded one) and the skip truck (swaps the compactor skip).",
  },
  { title: "Hand over", text: "Whatever isn't finished goes on the handover to the next shift." },
];

export function PmShift() {
  const q = usePmShift();
  return (
    <div>
      <PageHeader
        eyebrow="After dispatch"
        title="PM shift & yard"
        badges={<DataSourceBadge kind="simulated" />}
        actions={
          <Link className="button button--sm" to="/closeout?tab=gtdr">
            Close-out GTDRs →
          </Link>
        }
      >
        The afternoon shift: one PM associate, a supervisor and a manager. The night (sort) shift has two supervisors and
        a manager; the morning (dispatch) shift has one of each. The PM associate works through the yard and the floor in
        priority order and hands over whatever isn't done.
      </PageHeader>
      {q.isLoading ? <LoadingState /> : q.error ? <ErrorState error={q.error} /> : q.data ? <Body d={q.data} /> : null}
    </div>
  );
}

function Body({ d }: { d: PmShiftView }) {
  const a = d.associate;
  const duties = Object.entries(a.minutes_by_duty).sort((x, y) => y[1] - x[1]);
  const totalMin = duties.reduce((s, [, v]) => s + v, 0);
  return (
    <div className="stack v24-page" data-testid="pm-shift">
      <StatRow>
        <Stat label="Clock" value={d.now_clock} sub={d.ended ? "PM shift ended" : (d.on_site.shifts.join(" · ") || "no shift on site")} />
        <Stat label="Supervisors on site" value={<span data-testid="pm-onsite-sup">{d.on_site.supervisors}</span>} />
        <Stat label="Managers on site" value={d.on_site.managers} />
        <Stat label="PM associates" value={d.on_site.pm_associates} />
        <Stat label="Trucks today" value={d.trucks.length} sub={`${d.trucks.filter((t) => t.status === "expected").length} still expected`} />
        <Stat label="On the floor for tomorrow" value={d.on_floor_for_tomorrow.toLocaleString()} sub="parcels unloaded early" />
      </StatRow>

      <Card title="Leaders — who is on which shift">
        <div className="dt" data-testid="pm-leaders">
          <table>
            <thead>
              <tr>
                <th scope="col">Shift</th>
                <th scope="col">Hours</th>
                <th scope="col" className="num">Supervisors</th>
                <th scope="col" className="num">Managers</th>
                <th scope="col" className="num">Associates</th>
                <th scope="col">People</th>
                <th scope="col">Duties</th>
              </tr>
            </thead>
            <tbody>
              {d.leaders.map((l) => {
                // the PM associate has its own rota row (10:00–21:00), separate from the PM leaders
                const here =
                  l.shift === "PM associate" ? d.on_site.pm_associates > 0 && !d.ended : d.on_site.shifts.includes(l.shift);
                return (
                  <tr key={l.shift}>
                    <th scope="row" className="pm-rowhead">
                      {l.shift}{" "}
                      {here && (
                        <span className="pill pill--good">
                          <span aria-hidden>●</span> on site
                        </span>
                      )}
                    </th>
                    <td className="tabular">
                      {l.start}–{l.end}
                    </td>
                    <td className="num">{l.supervisors}</td>
                    <td className="num">{l.managers}</td>
                    <td className="num">{l.associates}</td>
                    <td className="tabular">{l.people.join(", ")}</td>
                    <td>
                      <span className="v24-wrap">{l.duties}</span>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </Card>

      <Card title={`PM associate — ${a.login}`}>
        <div className="pm-assoc" data-testid="pm-associate">
          <div>
            <div className="muted v24-small">Shift {a.shift} · now</div>
            <p className="pm-assoc__now" data-testid="pm-task">
              <strong>{duty(a.task)}</strong>
              {a.task_detail && <span className="muted"> — {a.task_detail}</span>}
            </p>
            <Meter label="Utilisation (busy ÷ time on shift so far)" value={Math.round(a.utilisation * 100)} max={100} />
            <p className="muted v24-small" style={{ margin: 0 }}>
              {Math.round(a.busy_minutes)} busy minutes so far.
            </p>
            <h3 className="page-section-title">Duties, in priority order</h3>
            <ol className="v24-list">
              {DUTIES.map((x) => (
                <li key={x.title}>
                  <strong>{x.title}.</strong> <span className="muted">{x.text}</span>
                </li>
              ))}
            </ol>
          </div>
          <div>
            <h3 className="page-section-title" style={{ marginTop: 0 }}>
              Minutes by duty
            </h3>
            {duties.length === 0 ? (
              <p className="muted">Nothing done yet — the PM shift starts at 14:00.</p>
            ) : (
              <table className="pm-duties" data-testid="pm-duties">
                <thead>
                  <tr>
                    <th scope="col">Duty</th>
                    <th scope="col">Minutes</th>
                  </tr>
                </thead>
                <tbody>
                  {duties.map(([k, v]) => (
                    <tr key={k}>
                      <td>{duty(k)}</td>
                      <td>
                        <Bar value={v} max={totalMin} text={`${Math.round(v)} min`} label={`${duty(k)}: ${Math.round(v)} minutes`} />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>
        </div>
      </Card>

      <Card title="Chores">
        <div className="pm-gauges" data-testid="pm-chores">
          {d.chores.map((c) => (
            <div key={c.key}>
              <Meter label={c.label} value={c.done} max={c.total} />
              <div className="muted v24-small" style={{ marginTop: -8, marginBottom: 8 }}>
                {c.when}
                {c.total > 0 && c.done >= c.total ? " · ✓ done" : ""}
              </div>
            </div>
          ))}
        </div>
        <h3 className="page-section-title">Compactor & pallet trailer</h3>
        <div className="pm-gauges" data-testid="pm-gauges">
          <div>
            <Meter label="Compactor skip (cardboard loads)" value={d.compactor.loads} max={d.compactor.capacity} />
            <div className="v24-small">
              {d.compactor.full ? (
                <span className="pill pill--bad">
                  <span aria-hidden>▲</span> full — needs the skip truck
                </span>
              ) : (
                <span className="muted">Room for {d.compactor.capacity - d.compactor.loads} more load(s).</span>
              )}
            </div>
          </div>
          <div>
            <Meter label="Pallet trailer (pallet stacks)" value={d.pallet_trailer.stacks} max={d.pallet_trailer.capacity} />
            <div className="muted v24-small">
              {d.pallet_trailer.shipped_stacks} stack(s) shipped on swapped trailers · {d.pallet_trailer.at_bay} waiting in the
              bay
            </div>
          </div>
        </div>
      </Card>

      <Card title="Trucks in the yard">
        <TrucksTable trucks={d.trucks} />
        <p className="muted v24-small" data-testid="pm-gtdr-rule">
          <strong>GTDR rule.</strong> {d.gtdr_rule}
        </p>
      </Card>

      <div className="grid-2">
        <Card title={d.ended ? "Handover to the next shift" : "Still open — PM shift in progress"}>
          {!d.ended && (
            <>
              <p className="muted v24-small" style={{ marginTop: 0 }}>
                Work still open while the PM associate is on shift. Whatever is left when they go off shift ({a.shift.split("–")[1] ?? "end of shift"}) becomes the handover.
              </p>
              {(d.outstanding ?? []).length === 0 ? (
                <p className="muted" data-testid="pm-outstanding-empty">
                  Nothing open right now.
                </p>
              ) : (
                <ul className="v24-list" data-testid="pm-outstanding">
                  {d.outstanding.map((h, i) => (
                    <li key={i}>{h}</li>
                  ))}
                </ul>
              )}
            </>
          )}
          {d.handover.length === 0 ? (
            d.ended && <p className="muted">Nothing to hand over.</p>
          ) : (
            <ul className="v24-list" data-testid="pm-handover">
              {d.handover.map((h, i) => (
                <li key={i}>{h}</li>
              ))}
            </ul>
          )}
          <p className="muted v24-small">
            The handover goes into the <Link to="/next-shift">next-shift pack</Link>.
          </p>
        </Card>
        <Card title="Log">
          {d.log.length === 0 ? (
            <p className="muted">Nothing logged yet.</p>
          ) : (
            <ul className="v24-list" data-testid="pm-log">
              {[...d.log].reverse().slice(0, 15).map((l, i) => (
                <li key={i}>
                  <span className="tabular muted">{l.clock}</span> {l.what}
                </li>
              ))}
            </ul>
          )}
        </Card>
      </div>
    </div>
  );
}

export function Bar({ value, max, text, label }: { value: number; max: number; text: string; label: string }) {
  const pct = max > 0 ? Math.max(0, Math.min(100, (value / max) * 100)) : 0;
  return (
    <span className="v24-bar">
      <span className="v24-bar__track" role="img" aria-label={label}>
        <span className="v24-bar__fill" style={{ width: `${pct}%`, display: "block" }} />
      </span>
      <span className="v24-bar__text">{text}</span>
    </span>
  );
}

function TrucksTable({ trucks }: { trucks: YardTruck[] }) {
  const [open, setOpen] = useState<Record<string, boolean>>({});
  return (
    <div className="dt" data-testid="pm-trucks" style={{ maxHeight: "none" }}>
      <table>
        <thead>
          <tr>
            <th scope="col">
              <span className="sr-only">Details</span>
            </th>
            <th scope="col">Truck</th>
            <th scope="col">Type</th>
            <th scope="col">Trip · trailer</th>
            <th scope="col">From</th>
            <th scope="col">ETA</th>
            <th scope="col">Status</th>
            <th scope="col" className="num">Door</th>
            <th scope="col" className="num">Unloaded</th>
            <th scope="col">GTDR</th>
          </tr>
        </thead>
        <tbody>
          {trucks.map((t) => {
            const isOpen = !!open[t.id];
            const filed = t.gtdr_records.filter((g) => g.status === "filed").length;
            return (
              <Fragment key={t.id}>
                <tr data-testid={`pm-truck-${t.id}`}>
                  <td>
                    <button
                      className="pm-expand"
                      aria-expanded={isOpen}
                      aria-controls={`gtdr-${t.id}`}
                      aria-label={`${isOpen ? "Hide" : "Show"} GTDR for ${t.id}`}
                      onClick={() => setOpen({ ...open, [t.id]: !isOpen })}
                      data-testid={`pm-expand-${t.id}`}
                    >
                      {isOpen ? "▾" : "▸"}
                    </button>
                  </td>
                  <td className="tabular">{t.id}</td>
                  <td title={t.type_label}>{t.type_label.replace(/\s*\(.*\)$/, "")}</td>
                  <td className="tabular">
                    {t.trip_id ? `${t.trip_id} · ` : ""}
                    {t.trailer}
                  </td>
                  <td>{t.origin}</td>
                  <td className="tabular">
                    {t.eta_clock}
                    {t.late_minutes > 0 && <span className="late"> +{Math.round(t.late_minutes)}m</span>}
                  </td>
                  <td>
                    <Pill value={t.status === "expected" ? "en_route" : t.status === "docked" ? "unloading" : t.status} label={t.status} />
                    {t.departed_clock ? <span className="muted tabular"> {t.departed_clock}</span> : t.arrived_clock ? <span className="muted tabular"> {t.arrived_clock}</span> : null}
                  </td>
                  <td className="num">{t.door ?? "—"}</td>
                  <td className="num tabular">{t.units > 0 ? `${t.unloaded.toLocaleString()}/${t.units.toLocaleString()}` : "—"}</td>
                  <td className="tabular">{t.gtdr_records.length === 0 ? <span className="muted">none yet</span> : `${filed}/${t.gtdr_records.length} filed`}</td>
                </tr>
                {isOpen && (
                  <tr className="pm-detail-row" id={`gtdr-${t.id}`}>
                    <td colSpan={10}>
                      {t.why && <p className="muted v24-small" style={{ marginTop: 0 }}>Why it is here: {t.why}{t.planned_for ? ` (planned ${t.planned_for})` : ""}.</p>}
                      {t.gtdr_records.length === 0 ? (
                        <p className="muted v24-small" style={{ margin: 0 }}>
                          No GTDR yet — one is opened when the truck arrives (outside phase, then inside).
                        </p>
                      ) : (
                        <div className="pm-gtdr">
                          {t.gtdr_records.map((g) => (
                            <GtdrCard key={g.gtdr_id} g={g} />
                          ))}
                        </div>
                      )}
                    </td>
                  </tr>
                )}
              </Fragment>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

function GtdrCard({ g }: { g: GtdrRecord }) {
  return (
    <div className="pm-gtdr__rec" data-testid={`gtdr-${g.gtdr_id}`}>
      <div className="pm-gtdr__head">
        <strong className="tabular">{g.gtdr_id}</strong>
        <span>{g.direction.replace(/_/g, " ")}</span>
        <span className={`pill pill--${g.status === "filed" ? "good" : "warn"}`}>
          <span aria-hidden>{g.status === "filed" ? "✓" : "…"}</span> {g.status}
        </span>
      </div>
      <div className="muted tabular">
        {g.trailer}
        {g.seal ? ` · seal ${g.seal}` : ""} · door {g.door ?? "—"} · scheduled {g.scheduled}
        {g.actual ? ` · actual ${g.actual}` : ""}
        {g.filed_clock ? ` · filed ${g.filed_clock}` : ""}
      </div>
      <div className="muted">{g.reason}</div>
      {g.phases.map((p, i) => {
        const done = p.status === "done";
        return (
          <div key={p.phase} className="pm-phase">
            <div className="pm-phase__head">
              <span>
                {i + 1}. {p.label}
              </span>
              <span className={`pill pill--${done ? "good" : "neutral"} v24-pill-plain`}>
                {done ? `✓ done ${p.done_clock ?? ""}${p.by ? ` by ${p.by}` : ""}` : p.status.replace(/_/g, " ")}
              </span>
            </div>
            <ul aria-label={`${p.label} checklist`}>
              {p.items.map((it) => (
                <li key={it}>
                  <span className={`pm-check${done ? " pm-check--done" : ""}`} aria-hidden>
                    {done ? "✓" : "○"}
                  </span>
                  <span>
                    {it}
                    <span className="sr-only">{done ? " (done)" : " (not done)"}</span>
                  </span>
                </li>
              ))}
            </ul>
          </div>
        );
      })}
    </div>
  );
}
