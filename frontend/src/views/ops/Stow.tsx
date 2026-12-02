// Stow & buffers (live): buffer-level metrics (full bays, jackpot rate,
// no-read rate, current volume, share of station volume, avg PPH), the aisle
// fill grid, and the problem-solve queue with rebalancing levers.
import type { LiveState } from "../../api/runtime";
import { pctv } from "../../api/runtime";
import { Link } from "react-router-dom";
import { useMissingParcels } from "../../api/v24";
import type { Finger, StowAisle, StowCluster } from "../../api/runtimeV2";
import { DataUpdated } from "../../components/DataUpdated";
import { Card } from "../../components/Card";
import { type Column, DataTable } from "../../components/DataTable";
import { DataSourceBadge } from "../../components/DataSourceBadge";
import { PageHeader } from "../../components/PageHeader";
import { ActButton, LiveGate, Pill, Stat, StatRow } from "../../components/live";

type Buffer = LiveState["views"]["stow_buffers"][number];

export function StowBuffers() {
  return (
    <div>
      <PageHeader eyebrow="Sort" title="Stow & Buffers" badges={<DataSourceBadge kind="simulated" />}>
        Buffer-level stow metrics and aisle bay fill. A full bay overflows to jackpot, cleared by problem solve.
      </PageHeader>
      <LiveGate>{(s) => <StowBody s={s} />}</LiveGate>
    </div>
  );
}

/** v2.4: missing parcels (stow buffered 60+ min) — count plus a link to the locator page. */
function MissingStat() {
  const q = useMissingParcels();
  const m = q.data;
  return (
    <Stat
      label="Missing parcels"
      value={<span data-testid="stow-missing-count">{m ? m.summary.missing_open : "—"}</span>}
      sub={
        <Link to="/missing-parcels" data-testid="stow-missing-link">
          {m ? `${m.stow_buffered_now} stow buffered · find them →` : "find them →"}
        </Link>
      }
    />
  );
}

function StowBody({ s }: { s: LiveState }) {
  const snap = s.snapshot;
  const cols: Column<Buffer>[] = [
    { key: "buffer", label: "Buffer" },
    { key: "status", label: "Status", render: (b) => <Pill value={b.status === "active" ? "running" : b.status} label={b.status} /> },
    { key: "full_bays", label: "Full bays", num: true, render: (b) => `${b.full_bays}/${b.bays}` },
    { key: "jackpot_rate", label: "Jackpot rate", num: true, render: (b) => pctv(b.jackpot_rate, 2) },
    { key: "no_read_rate", label: "No-read rate", num: true, render: (b) => pctv(b.no_read_rate, 2) },
    { key: "current_volume", label: "Current volume", num: true },
    { key: "pct_station_volume", label: "% of station volume", num: true, render: (b) => pctv(b.pct_station_volume) },
    { key: "avg_pph", label: "Avg PPH", num: true },
  ];
  return (
    <div className="stack">
      <StatRow>
        <Stat label="Stowers" value={snap.stow.stowers} sub={`plan ${snap.stow.planned_stowers}`} />
        <Stat label="Stow WIP" value={`${snap.stow.wip_minutes.toFixed(1)}m`} sub={`${snap.stow.wip_packages} pkgs · band ${snap.stow.wip_target_min}–${snap.stow.wip_target_max}`} />
        <Stat label="Stowed" value={snap.stow.stowed.toLocaleString()} />
        <Stat label="Jackpot" value={snap.sort.jackpot} />
        <Stat label="Problem solve" value={snap.induct.problem_queue} sub="queued" />
        <Stat label="Flex (VET) left" value={snap.labor.flex_remaining} />
        <MissingStat />
      </StatRow>
      <div className="toolbar-inline">
        <ActButton action={{ kind: "add_stowers", amount: 2 }} label="VET 2 stowers" testId="vet-stowers" />
        <ActButton action={{ kind: "move_associates", target: "stow", amount: 1, params: { from_role: "problem_solve", to_role: "stow" } }} label="Move 1 problem solve → stow" />
        <ActButton action={{ kind: "move_associates", target: "problem_solve", amount: 1, params: { from_role: "stow", to_role: "problem_solve" } }} label="Move 1 stow → problem solve" />
        <ActButton action={{ kind: "open_induct_line" }} label="Open spare induct line" />
      </div>
      <FloorLayout s={s} />
      <StowBreakdown s={s} />
      <Fingers s={s} />
      <Card title="Stow buffers (aisle groups)">
        <DataTable testId="stow-buffers" columns={cols} rows={s.views.stow_buffers} rowKey={(b) => b.buffer} maxHeight={260} />
        <DataUpdated clock={snap.clock} />
      </Card>
      <Card title="Aisle bay fill">
        <div className="cluster-grid" data-testid="aisle-grid">
          {s.views.layout.aisles.map((a) => {
            const f = a.capacity ? a.level / a.capacity : 0;
            return (
              <div
                key={a.aisle}
                className="cluster-cell"
                title={`${a.aisle}: ${a.level}/${a.capacity}`}
                style={{ background: `color-mix(in srgb, var(--series-1) ${Math.round(f * 70)}%, var(--surface-1))`, color: f > 0.6 ? "#fff" : undefined, borderColor: f >= 1 ? "var(--status-critical)" : undefined }}
              >
                {a.aisle}
                <br />
                {Math.round(f * 100)}%
              </div>
            );
          })}
        </div>
      </Card>
    </div>
  );
}

const pct = (v: number | null | undefined, d = 1) => pctv(v, d);

// Floor layout (v2.1): sort zones A1–A26 and B1–B68 (B has two parallel sides,
// B1–B34 and B35–B68). Two facing zones share an aisle and one hamper; each
// stower is assigned 2–3 aisles. Non-conveyables go to the NC cage, sorted by
// zone range, then stowed by hand.
function FloorLayout({ s }: { s: LiveState }) {
  const st = s.views.stow_v2;
  const rule = st.aisle_rule;
  const aps = st.aisles_per_stower;
  const inRule = aps !== null && aps >= rule.min && aps <= rule.max;
  const sides = [...new Set(st.aisles.map((a) => a.side))];
  const stowerCount = st.stow_assignment.length;
  const outside = st.stow_assignment.filter((x) => x.aisles.length < rule.min || x.aisles.length > rule.max);
  const aisleCols: Column<StowAisle>[] = [
    { key: "aisle", label: "Aisle", filter: true },
    { key: "zones", label: "Facing zones", value: (a) => a.zones.join(" + ") },
    { key: "hamper", label: "Hamper (pkgs)", num: true },
    { key: "routes", label: "Routes", num: true },
    {
      key: "stowers",
      label: "Stowers",
      value: (a) => a.stowers.join(", "),
      render: (a) => (a.stowers.length ? a.stowers.join(", ") : <span className="late">unassigned</span>),
    },
  ];
  const nc = st.nc;
  const ncZones = Object.entries(nc.by_zone_range).sort(([a], [b]) => a.localeCompare(b, undefined, { numeric: true }));
  return (
    <>
      <Card title="Floor layout — aisles, hampers and stower assignment">
        <StatRow>
          <Stat
            label="Aisles per stower"
            value={<span data-testid="aisles-per-stower">{aps === null ? "—" : aps.toFixed(1)}</span>}
            sub={
              <>
                rule {rule.min}–{rule.max} ·{" "}
                {aps === null ? "no stowers" : inRule ? "within rule" : <span className="late">{aps < rule.min ? "below rule" : "above rule"}</span>}
              </>
            }
          />
          <Stat label="Active aisles" value={st.aisles.length} sub="2 facing zones · 1 hamper each" />
          <Stat label="Assigned stowers" value={stowerCount} sub={outside.length ? <span className="late">{outside.length} outside rule</span> : "all within rule"} />
          <Stat label="Help stows" value={st.help_stows.toLocaleString()} sub="stowed outside own aisles" />
          <Stat label="NC cage" value={nc.cage} sub={`${nc.inducted.toLocaleString()} NC inducted`} />
        </StatRow>
        <div className="grid-2">
          <div data-testid="aisle-table">
            {sides.map((side) => {
              const rows = st.aisles.filter((a) => a.side === side);
              return (
                <div key={side}>
                  <h3 className="page-section-title">
                    Side {side} · {rows.length} aisles · {rows.reduce((x, a) => x + a.hamper, 0).toLocaleString()} in hampers
                  </h3>
                  <DataTable testId={`aisles-${side}`} columns={aisleCols} rows={rows} rowKey={(a) => a.aisle} maxHeight={260} empty="No active aisles." />
                </div>
              );
            })}
            {sides.length === 0 && <p className="muted">No active aisles yet.</p>}
          </div>
          <div>
            <h3 className="page-section-title">Stower assignment ({stowerCount})</h3>
            <DataTable
              testId="stow-assignment"
              columns={[
                { key: "login", label: "Stower", filter: true },
                { key: "aisles", label: "Aisles", value: (x) => x.aisles.join(", ") },
                {
                  key: "n",
                  label: "Count",
                  num: true,
                  value: (x) => x.aisles.length,
                  render: (x) =>
                    x.aisles.length < rule.min || x.aisles.length > rule.max ? (
                      <span>
                        {x.aisles.length} <span className="cell-tag cell-tag--behind">outside {rule.min}–{rule.max}</span>
                      </span>
                    ) : (
                      x.aisles.length
                    ),
                },
              ]}
              rows={st.stow_assignment}
              rowKey={(x) => x.login}
              maxHeight={560}
              empty="No stowers assigned yet."
            />
          </div>
        </div>
        <p className="muted" style={{ fontSize: 12 }}>
          Sort zones A1–A26 and B1–B68; B runs as two parallel sides (B1–B34, B35–B68). Two facing zones share one aisle and
          one hamper (e.g. B19-B20); a package's slot reads zone-level-position, e.g. B19-3C. Each stower covers 2–3 aisles.
        </p>
        <DataUpdated clock={s.snapshot.clock} />
      </Card>
      <Card title="NC cage — non-conveyables">
        <div data-testid="nc-cage">
          <StatRow>
            <Stat label="In NC cage" value={nc.cage} />
            <Stat label="NC inducted today" value={nc.inducted.toLocaleString()} />
            <Stat label="NC stowers" value={nc.stowers.length} sub={nc.stowers.join(", ") || "none"} />
          </StatRow>
          {ncZones.length === 0 ? (
            <p className="muted" style={{ fontSize: 13 }}>
              The cage is empty — every non-conveyable has been stowed.
            </p>
          ) : (
            <table className="ladder">
              <thead>
                <tr>
                  <th>Zone range</th>
                  <th className="num">Packages in cage</th>
                </tr>
              </thead>
              <tbody>
                {ncZones.map(([z, n]) => (
                  <tr key={z}>
                    <td>{z}</td>
                    <td className="num tabular">{n.toLocaleString()}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          <p className="muted" style={{ fontSize: 12 }}>
            Non-conveyables come off the NC flexi belt into the cage, sorted by zone range, then a stower takes them to their
            zones by hand.
          </p>
        </div>
      </Card>
    </>
  );
}

function StowBreakdown({ s }: { s: LiveState }) {
  const rows = s.views.stow_v2.clusters;
  const cols: Column<StowCluster>[] = [
    { key: "cluster", label: "Cluster" },
    { key: "planned", label: "Planned", num: true },
    { key: "arrived", label: "Arrived", num: true },
    { key: "inducted", label: "Inducted", num: true },
    { key: "stow_buffered", label: "Stow buffered", num: true },
    { key: "stowed", label: "Stowed", num: true },
    { key: "stow_plan", label: "Stow / plan", num: true, render: (c) => pct(c.stow_plan) },
    { key: "ps", label: "PS", num: true },
    { key: "jackpot_buffered", label: "Jackpot buffered", num: true },
    { key: "unopened_bags", label: "Unopened bags", num: true },
    { key: "minutes_of_work", label: "Minutes of work", num: true, value: (c) => c.minutes_of_work ?? "—" },
    { key: "stow_rate", label: "Stow rate (/h)", num: true },
    { key: "scan_compliance", label: "Scan comp.", num: true, render: (c) => pct(c.scan_compliance, 2) },
    { key: "active_stowers", label: "Active stowers", num: true },
  ];
  return (
    <Card title="Stow breakdown per cluster">
      <DataTable testId="stow-clusters" columns={cols} rows={rows} rowKey={(c) => c.cluster} maxHeight={320} />
      <DataUpdated clock={s.snapshot.clock} />
    </Card>
  );
}

function Fingers({ s }: { s: LiveState }) {
  const rows = s.views.stow_v2.fingers;
  const cols: Column<Finger>[] = [
    { key: "machine", label: "Machine" },
    {
      key: "status",
      label: "Status",
      render: (f) => (
        <>
          <Pill value={f.status === "Active" ? "running" : "down"} label={f.status} />
          {f.full_bay && <> <Pill value="jam" label="Full bay" /></>}
          {f.rebalanced_to && <span className="muted"> → {f.rebalanced_to}</span>}
        </>
      ),
    },
    { key: "clusters", label: "Clusters", value: (f) => f.clusters.join(", ") },
    {
      key: "buffer",
      label: "Full bay",
      num: true,
      render: (f) => (
        <span title={`${f.full_bay_events} full-bay event(s) today`}>
          {f.buffer}/{f.bay_capacity}
        </span>
      ),
    },
    { key: "jackpot_rate", label: "Jackpot rate", num: true, render: (f) => pct(f.jackpot_rate, 2) },
    { key: "no_read_rate", label: "No-read rate", num: true, render: (f) => pct(f.no_read_rate, 2) },
    { key: "current_volume", label: "Current volume", num: true },
    { key: "pct_station_volume", label: "% station volume", num: true, render: (f) => pct(f.pct_station_volume, 0) },
    { key: "avg_pph", label: "Avg PPH", num: true },
    {
      key: "act",
      label: "",
      render: (f) => <ActButton action={{ kind: "rebalance_finger", target: f.machine }} label="Rebalance" testId={`rebalance-${f.machine}`} />,
    },
  ];
  return (
    <Card title="Stow buffer (fingers)">
      <DataTable
        testId="stow-fingers"
        columns={cols}
        rows={rows}
        rowKey={(f) => f.machine}
        maxHeight={320}
        rowClass={(f) => (f.status === "Down" ? "row-risk" : f.full_bay ? "row-warn" : undefined)}
      />
      <p className="muted" style={{ fontSize: 12 }}>
        A full bay diverts to the jackpot. Rebalance points the finger's clusters at the least-loaded finger (container
        builders follow).
      </p>
      <DataUpdated clock={s.snapshot.clock} />
    </Card>
  );
}

export function ProblemSolve() {
  return (
    <div>
      <PageHeader eyebrow="Sort" title="Problem Solve" badges={<DataSourceBadge kind="simulated" />}>
        No-reads, multi-reads, misapplied labels, damaged packages and jackpot clears waiting for manual resolution.
      </PageHeader>
      <LiveGate>
        {(s) => {
          const ps = s.views.problem_solve;
          return (
            <div className="stack">
              <StatRow>
                <Stat label="Queue" value={ps.queue} />
                <Stat label="Resolved today" value={ps.resolved} />
                {Object.entries(ps.by_reason).map(([k, v]) => (
                  <Stat key={k} label={k.replace(/_/g, " ")} value={v} />
                ))}
                <Stat label="Associates" value={ps.associates.length} sub={ps.associates.join(", ")} />
              </StatRow>
              <div className="toolbar-inline">
                <ActButton action={{ kind: "move_associates", target: "problem_solve", amount: 1, params: { from_role: "stow", to_role: "problem_solve" } }} label="Reinforce: move 1 stow → problem solve" />
              </div>
              <Card title="Queue">
                <DataTable
                  testId="ps-queue"
                  columns={[
                    { key: "tracking_id", label: "Tracking ID", filter: true },
                    { key: "reason", label: "Reason", filter: true, render: (r) => <Pill value={r.reason === "jackpot" ? "planned" : "ready"} label={r.reason?.replace(/_/g, " ")} /> },
                    { key: "route_id", label: "Route", filter: true },
                  ]}
                  rows={ps.items}
                  rowKey={(r) => r.tracking_id}
                  empty="Queue is clear."
                />
              </Card>
            </div>
          );
        }}
      </LiveGate>
    </div>
  );
}
