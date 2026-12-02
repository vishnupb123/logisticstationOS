// Next shift (v2.4): the pack the night shift starts from. It is built when
// the final truckfile is published in the PM close-out: where tomorrow's
// volume comes from, trucks still to come and already here, risks with their
// mitigation and owner, the three calculators run for tomorrow, the plan's
// options, VET/VTO, rotation, the shift leaders and the PM handover.
// Downloadable as a PDF. Simulated only.
import { Link } from "react-router-dom";
import { errText, useApprovePlan } from "../../api/v23";
import { NEXT_SHIFT_PDF_URL, type NextShiftPack, type Risk, useNextShift } from "../../api/v24";
import { Card } from "../../components/Card";
import { DataTable } from "../../components/DataTable";
import { DataSourceBadge } from "../../components/DataSourceBadge";
import { PageHeader } from "../../components/PageHeader";
import { ErrorState, LoadingState } from "../../components/QueryStates";
import { ActionClassChip } from "../../components/WhoDoesWhat";
import { Stat, StatRow } from "../../components/live";
import "./V24.css";

const SEV: Record<Risk["severity"], { tone: string; icon: string; rank: number }> = {
  high: { tone: "bad", icon: "▲", rank: 0 },
  medium: { tone: "warn", icon: "●", rank: 1 },
  low: { tone: "neutral", icon: "○", rank: 2 },
};
const n1 = (v: number | null | undefined) => (v === null || v === undefined ? "—" : (Math.round(v * 10) / 10).toLocaleString());

export function NextShift() {
  const q = useNextShift();
  return (
    <div>
      <PageHeader
        eyebrow="People"
        title="Next shift"
        badges={<DataSourceBadge kind="simulated" />}
        actions={q.data ? <Actions d={q.data} refetch={() => q.refetch()} /> : null}
      >
        Everything the night shift needs to start: where tomorrow's volume comes from, which trucks are coming or already
        here, the risks and who owns them, the calculators run for tomorrow and the plan. Built when the final truckfile is
        published in the PM close-out.
      </PageHeader>
      {q.isLoading ? <LoadingState /> : q.error ? <ErrorState error={q.error} /> : q.data ? <Body d={q.data} /> : null}
    </div>
  );
}

function Actions({ d, refetch }: { d: NextShiftPack; refetch: () => void }) {
  const approve = useApprovePlan();
  return (
    <div className="ns-actions">
      {d.plan_status === "draft" && (
        <button
          className="button button--primary button--sm"
          disabled={approve.isPending}
          onClick={() => approve.mutate(undefined, { onSuccess: refetch })}
          data-testid="ns-approve"
        >
          {approve.isPending ? "…" : "Approve plan"}
        </button>
      )}
      {d.ready ? (
        <a className="button button--sm" href={NEXT_SHIFT_PDF_URL} download data-testid="ns-pdf">
          Download next-shift PDF
        </a>
      ) : (
        <span className="button button--sm" aria-disabled="true" data-testid="ns-pdf-disabled" title="Available once the final truckfile is published">
          Download next-shift PDF
        </span>
      )}
      <Link className="button button--sm" to="/closeout?tab=plan" data-testid="ns-plan-link">
        Shift plan tab →
      </Link>
      {approve.error && (
        <span className="late v24-small" role="alert">
          {errText(approve.error)}
        </span>
      )}
    </div>
  );
}

function Body({ d }: { d: NextShiftPack }) {
  const v = d.volume;
  const stillToCome = v.still_to_come ?? v.linehaul_in_time - v.already_on_floor - v.arrived_on_trailer;
  const risks = [...d.risks].sort((a, b) => SEV[a.severity].rank - SEV[b.severity].rank);
  const p = d.plan;
  return (
    <div className="stack v24-page" data-testid="next-shift">
      {!d.ready && (
        <p className="v24-note" role="status" data-testid="ns-not-ready">
          <strong>Not ready yet.</strong> The next-shift pack is built when the final truckfile is published in the PM
          close-out (truckfile v{d.truckfile_version} so far). Until then this page shows what is already known; the PDF
          becomes available then.
        </p>
      )}
      <StatRow>
        <Stat label="For" value={<span className="tabular v24-date">{d.date}</span>} sub={`as of ${d.generated_clock}`} />
        <Stat label="OFD volume" value={v.ofd_volume.toLocaleString()} sub={`${v.linehaul_at_risk.toLocaleString()} at risk`} />
        <Stat
          label="Final truckfile"
          value={d.final_published_clock ?? "—"}
          sub={d.final_published_clock ? `v${d.truckfile_version}` : "not published yet"}
        />
        <Stat
          label="Plan"
          value={d.plan_version ? `v${d.plan_version}` : "—"}
          sub={
            d.plan_status ? (
              <span className={`pill pill--${d.plan_status === "approved" ? "good" : "warn"}`} data-testid="ns-plan-status">
                <span aria-hidden>{d.plan_status === "approved" ? "✓" : "✎"}</span> {d.plan_status}
              </span>
            ) : (
              "not drafted yet"
            )
          }
        />
        <Stat label="Risks" value={d.risks.length} sub={`${d.risks.filter((r) => r.severity === "high").length} high`} />
      </StatRow>

      <Card title="Risks — mitigation and owner">
        <DataTable
          testId="ns-risks"
          columns={[
            {
              key: "severity",
              label: "Severity",
              value: (r) => SEV[r.severity].rank,
              render: (r) => (
                <span className={`pill pill--${SEV[r.severity].tone} ns-sev`}>
                  <span aria-hidden>{SEV[r.severity].icon}</span> {r.severity[0].toUpperCase() + r.severity.slice(1)}
                </span>
              ),
            },
            { key: "risk", label: "Risk", render: (r) => <span className="v24-wrap v24-wrap--narrow">{r.risk}</span> },
            { key: "detail", label: "Detail", render: (r) => <span className="v24-wrap">{r.detail}</span> },
            { key: "mitigation", label: "Mitigation", render: (r) => <span className="v24-wrap">{r.mitigation}</span> },
            { key: "owner", label: "Owner", render: (r) => <span className="v24-wrap v24-wrap--narrow">{r.owner}</span> },
          ]}
          rows={risks}
          rowKey={(r) => `${r.risk}-${r.detail}`}
          rowClass={(r) => (r.severity === "high" ? "row-risk" : undefined)}
          empty="No risks flagged."
          maxHeight={900}
        />
      </Card>

      <div className="grid-2">
        <Card title="Where tomorrow's volume comes from">
          <table className="ns-kv" data-testid="ns-volume">
            <caption className="sr-only">Volume sources for tomorrow</caption>
            <tbody>
              <tr>
                <th scope="row">Already on the floor (unloaded today)</th>
                <td>{v.already_on_floor.toLocaleString()}</td>
              </tr>
              <tr>
                <th scope="row">On an early trailer (at a door)</th>
                <td>{v.arrived_on_trailer.toLocaleString()}</td>
              </tr>
              <tr>
                <th scope="row">Still to come — linehauls in time</th>
                <td>{stillToCome.toLocaleString()}</td>
              </tr>
              <tr>
                <th scope="row">At risk — expected after pick start (not in OFD)</th>
                <td>{v.linehaul_at_risk.toLocaleString()}</td>
              </tr>
              <tr>
                <th scope="row">Cancelled</th>
                <td>{v.cancelled.toLocaleString()}</td>
              </tr>
              <tr>
                <th scope="row">
                  Carry-over (rollover {v.rollover}, cluster transfer {v.cluster_transfer}, re-attempt {v.reattempt},
                  {v.wrong_route !== undefined ? ` wrong route ${v.wrong_route},` : ""} late trailer {v.late_trailer})
                </th>
                <td>{v.carryover.toLocaleString()}</td>
              </tr>
              <tr className="ns-total">
                <th scope="row">OFD volume (in-time linehauls + carry-over)</th>
                <td>{v.ofd_volume.toLocaleString()}</td>
              </tr>
            </tbody>
          </table>
        </Card>
        <Card title="Shift leaders & PM handover">
          <ul className="v24-list" data-testid="ns-leaders">
            {d.leaders.map((l) => (
              <li key={l.shift}>
                <strong>{l.shift}</strong> <span className="tabular muted">{l.start}–{l.end}</span> · {l.supervisors} supervisor
                {l.supervisors === 1 ? "" : "s"}, {l.managers} manager{l.managers === 1 ? "" : "s"}
                {l.associates ? `, ${l.associates} associate` : ""} — <span className="tabular">{l.people.join(", ")}</span>
                <div className="muted v24-small">{l.duties}</div>
              </li>
            ))}
          </ul>
          <h3 className="page-section-title">PM handover</h3>
          {d.pm_handover.length === 0 ? (
            <p className="muted">Nothing handed over.</p>
          ) : (
            <ul className="v24-list" data-testid="ns-handover">
              {d.pm_handover.map((h, i) => (
                <li key={i}>{h}</li>
              ))}
            </ul>
          )}
        </Card>
      </div>

      <Card title={`Trucks to come (${d.trucks_to_come.length})`}>
        <DataTable
          testId="ns-trucks-to-come"
          columns={[
            { key: "trip_id", label: "Trip" },
            { key: "origin", label: "From" },
            { key: "via", label: "Via", value: (t) => (t.via_ferry ? `ferry ${t.sailing ?? ""}` : "road") },
            { key: "planned", label: "Planned" },
            {
              key: "eta",
              label: "ETA",
              value: (t) => t.eta_minute,
              render: (t) => (
                <span className="tabular">
                  {t.eta}
                  {t.delay > 0 && <span className="late"> +{Math.round(t.delay)}m</span>}
                </span>
              ),
            },
            { key: "units", label: "Parcels", num: true, value: (t) => t.units },
            {
              key: "status",
              label: "Status",
              render: (t) => (
                <span className={`pill pill--${t.status === "on time" ? "good" : t.status === "cancelled" ? "bad" : "warn"}`}>
                  {t.status}
                </span>
              ),
            },
            { key: "last_checked", label: "Last checked", value: (t) => t.last_checked ?? "—" },
          ]}
          rows={d.trucks_to_come}
          rowKey={(t) => t.trip_id}
          rowClass={(t) => (t.status === "cancelled" ? "row-risk" : t.delay > 0 ? "row-warn" : undefined)}
          empty="No more trucks expected."
          maxHeight={420}
        />
      </Card>

      <Card title={`Already here (${d.trucks_already_here.length})`}>
        <DataTable
          testId="ns-trucks-here"
          columns={[
            { key: "trip_id", label: "Trip" },
            { key: "origin", label: "From" },
            { key: "arrived", label: "Arrived" },
            { key: "units", label: "Parcels", num: true },
            { key: "on_floor", label: "On the floor", num: true },
            { key: "on_trailer", label: "Still on the trailer", num: true },
          ]}
          rows={d.trucks_already_here}
          rowKey={(t) => t.trip_id}
          rowClass={(t) => (t.on_trailer > 0 ? "row-warn" : undefined)}
          empty="None of tomorrow's linehauls has arrived early yet."
        />
      </Card>

      {p ? (
        <Card title="The plan's options">
          <StatRow>
            <Stat label="Routes · SPR" value={`${p.needs.routes} · ${p.needs.spr}`} />
            <Stat label="Headcount needed" value={p.needs.headcount} sub={`expected show ${p.show.expected}`} />
            <Stat label="Gap" value={p.gap} sub={`${p.show.called_out} called out`} />
            <Stat label="Hours needed / paid" value={`${p.totals.needed_hours} / ${p.totals.show_hours}`} />
            <Stat label="TPH (with indirect)" value={p.totals.tph_with_indirect} sub={`${p.totals.tph_without_indirect} without`} />
          </StatRow>
          <DataTable
            testId="ns-options"
            columns={[
              {
                key: "name",
                label: "Option",
                render: (x) => (
                  <span>
                    {x.name}{" "}
                    {x.key === p.options.recommended && (
                      <span className="pill pill--good">
                        <span aria-hidden>★</span> Recommended
                      </span>
                    )}
                  </span>
                ),
              },
              { key: "planned_volume", label: "Planned volume", num: true, value: (x) => x.planned_volume.toLocaleString() },
              { key: "at_risk_volume_covered", label: "At-risk covered", num: true },
              { key: "peak_heads_needed", label: "Peak heads", num: true },
              { key: "needed_hours", label: "Needed h", num: true },
              { key: "paid_hours", label: "Paid h", num: true },
              { key: "tph", label: "TPH", num: true },
              { key: "vet", label: "VET", num: true },
              { key: "vto", label: "VTO", num: true },
              { key: "offer", label: "Offer" },
            ]}
            rows={p.options.options}
            rowKey={(x) => x.key}
          />
          <p className="v24-small">
            <strong>Why:</strong> {p.options.why}
          </p>
          <p className="muted v24-small">
            <ActionClassChip cls="system" compact /> Rule: {p.options.rule}
          </p>
        </Card>
      ) : (
        <Card title="The plan's options">
          <p className="muted">The plan is drafted in the evening close-out.</p>
        </Card>
      )}

      <div className="grid-2">
        <Card title="VET / VTO">
          {(d.opportunities.length === 0 && (p?.offers_recommended.length ?? 0) === 0) ? (
            <p className="muted" data-testid="ns-vetvto">
              No VET or VTO posted or recommended.
            </p>
          ) : (
            <ul className="v24-list" data-testid="ns-vetvto">
              {d.opportunities.map((o, i) => (
                <li key={o.id ?? i}>
                  {o.type} {o.time_frame} · {o.headcount} HC
                  {o.submitted !== undefined ? ` · ${o.accepted ?? 0}/${o.submitted} accepted` : ""}
                </li>
              ))}
              {p?.offers_recommended.map((o, i) => (
                <li key={`r${i}`}>
                  Recommended: {o.type} {o.frame} · {o.headcount} HC
                </li>
              ))}
            </ul>
          )}
        </Card>
        <Card title="Rotation & positions">
          {p ? (
            <ul className="v24-list" data-testid="ns-rotation">
              <li>
                Rotation compliance{" "}
                <strong>{p.rotation_compliance === null ? "—" : `${Math.round(p.rotation_compliance * 100)}%`}</strong> ·{" "}
                {p.rotation_violations} violation{p.rotation_violations === 1 ? "" : "s"}
              </li>
              <li>
                {p.assignments.length} planned positions · {p.assignments.filter((a) => !a.login).length} without an
                associate · {p.assignments.filter((a) => a.vet).length} VET
              </li>
              <li>
                Zones:{" "}
                {p.zones.map((z) => `${z.zone} ${z.volume.toLocaleString()}`).join(" · ")}
              </li>
            </ul>
          ) : (
            <p className="muted">Assigned with the plan.</p>
          )}
          <p className="muted v24-small">
            Full assignments in <Link to="/rotation">Shift rotation</Link>.
          </p>
        </Card>
      </div>

      {d.calculators ? <Calcs c={d.calculators} /> : (
        <Card title="Calculators for tomorrow">
          <p className="muted">Run for tomorrow once the plan exists.</p>
        </Card>
      )}
    </div>
  );
}

function Calcs({ c }: { c: NonNullable<NextShiftPack["calculators"]> }) {
  const t = c.tph.result;
  const ph = c.pick_hc.result;
  return (
    <Card title="Calculators for tomorrow">
      <p className="muted v24-small" style={{ marginTop: 0 }}>
        {c.note} Route cycle time: {c.rct_source}. <Link to="/calculators">Open the calculators</Link> to try other values.
      </p>
      <h3 className="page-section-title">TPH & headcount</h3>
      <StatRow>
        <Stat label="TPH" value={n1(t.tph)} sub="volume ÷ total hours" />
        <Stat label="SPH" value={n1(t.sph)} sub="volume ÷ direct hours" />
        <Stat label="Total hours" value={n1(t.total_hours)} />
        <Stat label="Sort heads needed" value={t.sort_hc_required} />
      </StatRow>
      <DataTable
        testId="ns-tph"
        columns={[
          { key: "task", label: "Task" },
          { key: "share", label: "Share" },
          { key: "volume", label: "Volume", num: true, value: (x) => x.volume.toLocaleString() },
          { key: "rate", label: "Rate", num: true },
          { key: "hc", label: "HC (exact)", num: true, value: (x) => x.hc.toFixed(2) },
          { key: "hc_required", label: "HC (rounded up)", num: true },
        ]}
        rows={t.tasks}
        rowKey={(x) => x.task}
      />
      <ul className="v24-list" style={{ marginTop: 8 }}>
        {t.targets.map((x) => (
          <li key={x.name}>
            <span className={`pill pill--${x.met ? "good" : "warn"}`}>
              <span aria-hidden>{x.met ? "✓" : "▲"}</span> {x.name} {x.tph} TPH {x.met ? "met" : "not met"}
            </span>{" "}
            {x.meaning}
          </li>
        ))}
      </ul>

      <h3 className="page-section-title">Pick & stage headcount</h3>
      <StatRow>
        <Stat label="SPR" value={n1(ph.spr)} />
        <Stat label="Pick heads" value={ph.pick_heads_required} sub={`exact ${n1(ph.pick_heads)}`} />
        <Stat label="Traffic controllers" value={ph.traffic_controllers} />
        <Stat label="Total heads needed" value={ph.total_heads_required} />
        <Stat label="Planned" value={ph.on_site} sub={`gap ${ph.gap > 0 ? "+" : ""}${ph.gap}`} />
      </StatRow>
      <p className={`pill pill--${ph.gap < 0 ? "bad" : ph.gap > 0 ? "info" : "good"}`} data-testid="ns-pick-advice" style={{ display: "inline-block" }}>
        <span aria-hidden>{ph.gap < 0 ? "▲" : ph.gap > 0 ? "▽" : "✓"}</span> {ph.advice}
      </p>

      <h3 className="page-section-title">Pick & stage progress per wave</h3>
      <DataTable
        testId="ns-waves"
        columns={[
          { key: "wave", label: "Wave", value: (w) => w.wave, render: (w) => <span>Wave {w.wave}</span> },
          { key: "stage_by", label: "Stage by" },
          { key: "routes", label: "Routes", num: true, value: (w) => `${w.routes} (${w.cumulative_routes})` },
          { key: "capacity_minutes", label: "Capacity", num: true, value: (w) => n1(w.capacity_minutes) },
          { key: "required_minutes", label: "Required", num: true, value: (w) => n1(w.required_minutes) },
          { key: "difference_minutes", label: "Diff", num: true, value: (w) => n1(w.difference_minutes) },
          {
            key: "at_risk",
            label: "At risk",
            value: (w) => (w.at_risk ? 1 : 0),
            render: (w) =>
              w.at_risk ? (
                <span className="pill pill--bad">
                  <span aria-hidden>▲</span> {w.routes_at_risk} route(s)
                </span>
              ) : (
                <span className="pill pill--good">
                  <span aria-hidden>✓</span> {n1(w.routes_ahead)} ahead
                </span>
              ),
          },
          { key: "heads_needed", label: "Heads", num: true },
        ]}
        rows={c.progress}
        rowKey={(w) => String(w.wave)}
        rowClass={(w) => (w.at_risk ? "row-risk" : undefined)}
      />
      <p className="muted v24-small">
        Capacity, required and diff are in associate-minutes. Provenance: {t.provenance}; {ph.provenance}.
      </p>
    </Card>
  );
}
