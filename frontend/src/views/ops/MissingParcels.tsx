// Missing parcels (v2.4): a parcel that drops into the aisle hamper is "stow
// buffered" until a stower scans it and then its bag. A small parcel can slip
// into the bag being stowed without a scan; after 60 minutes stow buffered it
// is missing. The locator ranks the bags it is most likely in from its
// cluster (the parcels that dropped into the hamper with it). Searching is
// physical: the button only issues a floor instruction — the record changes
// once a supervisor marks it "Done on floor". Simulated only.
import { useState } from "react";
import { Link } from "react-router-dom";
import { useStation } from "../../api/runtime";
import type { FloorTask } from "../../api/v23";
import { errText } from "../../api/v23";
import {
  BAG_RE,
  HAMPER,
  type MissingParcel,
  type MissingParcelsView,
  OPEN_STATUSES,
  useMissingParcels,
  useSearchBags,
} from "../../api/v24";
import { Card } from "../../components/Card";
import { type Column, DataTable } from "../../components/DataTable";
import { DataSourceBadge } from "../../components/DataSourceBadge";
import { PageHeader } from "../../components/PageHeader";
import { ErrorState, LoadingState } from "../../components/QueryStates";
import { ActionClassChip, FloorDoneButton } from "../../components/WhoDoesWhat";
import { Stat, StatRow } from "../../components/live";
import { Bar } from "./PmShift";
import "./V24.css";

const pct = (v: number) => `${Math.round(v * 100)}%`;
const bagLabel = (b: string) => (b === HAMPER ? "Hamper / floor" : b);

const OUTCOME: Record<string, { label: string; tone: string; icon: string }> = {
  found: { label: "Found", tone: "good", icon: "✓" },
  stowed_late: { label: "Stowed late", tone: "good", icon: "✓" },
  left_with_wrong_route: { label: "Left with wrong route", tone: "bad", icon: "▲" },
  rolled_over: { label: "Rolled over", tone: "warn", icon: "↻" },
  missing: { label: "Missing", tone: "bad", icon: "?" },
  not_found: { label: "Not found yet", tone: "warn", icon: "?" },
  searching: { label: "Search on the floor", tone: "info", icon: "⚑" },
};

function Outcome({ status }: { status: string }) {
  const o = OUTCOME[status] ?? { label: status.replace(/_/g, " "), tone: "neutral", icon: "" };
  return (
    <span className={`pill pill--${o.tone}`}>
      {o.icon && <span aria-hidden>{o.icon} </span>}
      {o.label}
    </span>
  );
}

export function MissingParcels() {
  const q = useMissingParcels();
  return (
    <div>
      <PageHeader
        eyebrow="Sort"
        title="Missing parcels"
        badges={<DataSourceBadge kind="simulated" />}
        actions={
          <Link className="button button--sm" to="/stow">
            Stow & Buffers →
          </Link>
        }
      >
        Parcels that stayed “stow buffered” in an aisle hamper too long, and where they most likely are. Searching bags is
        physical work: the button issues a floor instruction, and the record only changes once a supervisor marks it done
        on the floor.
      </PageHeader>
      {q.isLoading ? <LoadingState /> : q.error ? <ErrorState error={q.error} /> : q.data ? <Body d={q.data} /> : null}
    </div>
  );
}

function Body({ d }: { d: MissingParcelsView }) {
  const s = d.summary;
  const station = useStation();
  const tasks = station.data?.views.floor_tasks?.items ?? [];
  const open = d.items.filter((i) => OPEN_STATUSES.has(i.status));
  const closed = d.items.filter((i) => !OPEN_STATUSES.has(i.status));
  const lim = d.threshold_minutes;
  const backlog = d.over_threshold_backlog ?? s.over_threshold_backlog ?? 0;
  const aisleCols: Column<MissingParcelsView["by_aisle"][number]>[] = [
    { key: "aisle", label: "Aisle" },
    { key: "stow_buffered", label: "Stow buffered", num: true },
    { key: "oldest_minutes", label: "Oldest (min)", num: true, value: (r) => r.oldest_minutes, render: (r) => r.oldest_minutes.toFixed(1) },
    {
      key: "flag",
      label: `vs ${lim}-min limit`,
      value: (r) => r.oldest_minutes,
      render: (r) =>
        r.oldest_minutes >= lim ? (
          <span className="pill pill--bad">
            <span aria-hidden>▲</span> {lim}+ min — hamper backed up
          </span>
        ) : r.oldest_minutes >= lim * 0.75 ? (
          <span className="pill pill--warn">
            <span aria-hidden>●</span> near ({Math.round(lim - r.oldest_minutes)} min left)
          </span>
        ) : (
          <span className="muted">ok</span>
        ),
    },
  ];
  return (
    <div className="stack v24-page" data-testid="missing-parcels">
      <Card title="How it works">
        <ol className="v24-steps" data-testid="mp-how">
          {d.how.map((h) => (
            <li key={h}>{h}</li>
          ))}
        </ol>
      </Card>

      <StatRow>
        <Stat label="Stow buffered now" value={d.stow_buffered_now} sub={`oldest ${d.oldest_minutes.toFixed(0)} min`} />
        <Stat label={`Near ${lim} min`} value={d.near_threshold} sub="in the last quarter" />
        <Stat
          label="Over 60 min, backed-up hamper"
          value={<span data-testid="mp-backlog-count">{backlog}</span>}
          sub="still in the hamper — a stow WIP problem, not a search"
        />
        <Stat label="Missing — open" value={<span data-testid="mp-open-count">{s.missing_open}</span>} sub={`${s.flagged} flagged today`} />
        <Stat label="Found by search" value={s.found} sub={`${s.found_first_search} on the first search`} />
        <Stat label="Stowed late" value={s.stowed_late} />
        <Stat label="Left with wrong route" value={s.left_with_wrong_route} sub="driver returns it" />
        <Stat label="FSAF today" value={s.fsaf_today} sub="wrong-bag scans, caught & re-scanned" />
      </StatRow>

      <Card title={`Open (${open.length})`}>
        {open.length === 0 ? (
          <p className="muted" data-testid="mp-none-open">
            No missing parcels right now.
          </p>
        ) : (
          <div data-testid="mp-open">
            {open.map((it) => (
              <OpenItem key={it.id} it={it} tasks={tasks} />
            ))}
          </div>
        )}
      </Card>

      <Card title="Stow buffered by aisle">
        <p className="muted v24-small" style={{ marginTop: 0 }}>
          Parcels in the hamper not yet scanned to a bag, oldest first (parcels already flagged missing are listed above,
          not here). After {lim} minutes a parcel is missing only if parcels that dropped in after it were already stowed;
          if the whole hamper is backed up it is still in the hamper — a stow WIP problem, not a search. Rows in the last
          quarter before {lim} minutes are flagged.
        </p>
        <DataTable
          testId="mp-by-aisle"
          columns={aisleCols}
          rows={d.by_aisle}
          rowKey={(r) => r.aisle}
          rowClass={(r) => (r.oldest_minutes >= lim ? "row-risk" : r.oldest_minutes >= lim * 0.75 ? "row-warn" : undefined)}
          empty="Nothing stow buffered."
          maxHeight={360}
        />
      </Card>

      <Card title={`Resolved (${closed.length})`}>
        <ResolvedTable rows={closed} />
      </Card>
    </div>
  );
}

function OpenItem({ it, tasks }: { it: MissingParcel; tasks: FloorTask[] }) {
  const loc = it.locator;
  const rec = it.recommended_bags ?? [];
  const [picked, setPicked] = useState<string[] | null>(null);
  const selected = picked ?? rec;
  const m = useSearchBags();
  // the backend links the waiting search (status "searching", search_task FL-…); the live
  // floor-task list supplies its detail and the "Done on floor" button
  const pendingTask = it.search_task
    ? tasks.find((t) => t.id === it.search_task)
    : tasks.find((t) => t.kind === "search_bags" && t.intervention.target === it.id && t.status === "to_do");
  const pending =
    pendingTask && pendingTask.status === "to_do"
      ? pendingTask
      : it.search_task && it.status === "searching"
        ? { id: it.search_task, created_clock: it.searches.at(-1)?.clock ?? "", title: "Search bags" }
        : undefined;
  const toggle = (bag: string) =>
    setPicked(selected.includes(bag) ? selected.filter((b) => b !== bag) : [...selected, bag]);
  const valid = selected.length > 0 && selected.length <= 12 && selected.every((b) => BAG_RE.test(b));
  const ordered = loc ? loc.candidates.map((c) => c.bag).filter((b) => selected.includes(b)) : selected;
  return (
    <article className="mp-item" data-testid={`mp-item-${it.id}`} aria-labelledby={`mp-h-${it.id}`}>
      <div className="mp-item__head">
        <h3 id={`mp-h-${it.id}`} className="tabular">
          {it.id}
        </h3>
        <Outcome status={it.status} />
        <span className="tabular">{it.tracking_id}</span>
        <span className="muted">
          {it.size.replace(/_/g, " ").toLowerCase()} · aisle {it.aisle} · route {it.route_id} · its bag {it.bag}
        </span>
        <span className="muted tabular">
          into hamper {it.hamper_clock} · missing since {it.flagged_clock}
        </span>
      </div>
      {it.searches.length > 0 && (
        <p className="muted v24-small" style={{ margin: "0 0 6px" }}>
          Already searched: {it.searches.map((s) => `${s.clock} ${s.bags.map(bagLabel).join(", ")}`).join(" · ")}
          {it.resolution ? ` — ${it.resolution}` : ""}
        </p>
      )}
      {loc ? (
        <>
          <p className="mp-cover" data-testid={`mp-cover-${it.id}`}>
            <strong>
              {loc.bags_to_80} bag{loc.bags_to_80 === 1 ? " covers" : "s cover"} 80 %
            </strong>{" "}
            vs {loc.bags_in_aisle} bags in the aisle · cluster of {loc.cluster_size} parcels
          </p>
          <div className="dt" style={{ maxHeight: "none" }}>
            <table data-testid={`mp-locator-${it.id}`}>
              <caption className="sr-only">Bags ranked by how likely {it.id} is in them</caption>
              <thead>
                <tr>
                  <th scope="col">Search</th>
                  <th scope="col">Bag</th>
                  <th scope="col">Route</th>
                  <th scope="col">Probability</th>
                  <th scope="col" className="num">
                    Cumulative
                  </th>
                  <th scope="col" className="num">
                    Cluster parcels
                  </th>
                  <th scope="col">Stowed by</th>
                  <th scope="col">Last stow</th>
                </tr>
              </thead>
              <tbody>
                {loc.candidates.map((c) => {
                  const on = selected.includes(c.bag);
                  const isRec = rec.includes(c.bag);
                  return (
                    <tr key={c.bag}>
                      <td>
                        <input
                          type="checkbox"
                          checked={on}
                          onChange={() => toggle(c.bag)}
                          aria-label={`Search ${bagLabel(c.bag)}`}
                          disabled={!!pending}
                          data-testid={`mp-bag-${it.id}-${c.bag}`}
                        />
                      </td>
                      <td className="tabular">
                        {bagLabel(c.bag)}
                        {isRec && (
                          <span className="pill pill--info" style={{ marginLeft: 6 }}>
                            recommended
                          </span>
                        )}
                        {c.note && <div className="muted v24-small">{c.note}</div>}
                      </td>
                      <td className="tabular">{c.route_id ?? "—"}</td>
                      <td>
                        <Bar value={c.probability} max={1} text={pct(c.probability)} label={`${pct(c.probability)} likely`} />
                      </td>
                      <td className="num tabular">{pct(c.cumulative)}</td>
                      <td className="num">{c.cluster_parcels || "—"}</td>
                      <td className="tabular">{c.stowed_by.join(", ") || "—"}</td>
                      <td className="tabular">{c.last_stow_clock ?? "—"}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          <p className="muted mp-method">
            <strong>How the bags are ranked.</strong> {loc.method}
          </p>
        </>
      ) : (
        <p className="muted">No locator for this parcel.</p>
      )}
      <div className="mp-search">
        {pending ? (
          <div className="mp-pending" data-testid={`mp-pending-${it.id}`}>
            <ActionClassChip cls="floor" compact />
            <span>
              Floor instruction <strong className="tabular">{pending.id}</strong> issued at {pending.created_clock}: {pending.title}.
              Nothing changes here until it is marked done on the floor.
            </span>
            {pendingTask?.status === "to_do" && <FloorDoneButton id={pending.id} />}
          </div>
        ) : (
          <>
            <button
              className="button button--primary button--sm"
              disabled={!valid || m.isPending}
              onClick={() => m.mutate({ id: it.id, bags: ordered })}
              data-testid={`mp-search-${it.id}`}
              title="Issues a floor instruction — a person searches the bags"
            >
              {m.isPending ? "…" : `Search these bags (${selected.length})`}
              <span className="act__floor-tag" aria-hidden>
                ⚑ floor
              </span>
            </button>
            {picked && (
              <button className="button button--sm" onClick={() => setPicked(null)}>
                Back to recommended
              </button>
            )}
            {!valid && <span className="muted v24-small">Pick at least one bag (at most 12).</span>}
            <span className="muted v24-small">
              {selected.length > 0 ? `Order: ${ordered.map(bagLabel).join(" → ")}` : ""}
            </span>
          </>
        )}
      </div>
      {m.data && !pending && (
        <p className="mp-result" role="status" data-testid={`mp-result-${it.id}`}>
          {m.data.effect}
        </p>
      )}
      {m.data && pending && (
        <p className="sr-only" role="status">
          {m.data.effect}
        </p>
      )}
      {m.error && (
        <p className="late mp-result" role="alert">
          {errText(m.error)}
        </p>
      )}
    </article>
  );
}

function ResolvedTable({ rows }: { rows: MissingParcel[] }) {
  const cols: Column<MissingParcel>[] = [
    { key: "id", label: "ID", render: (r) => <span className="tabular">{r.id}</span> },
    { key: "tracking_id", label: "Parcel", filter: true },
    { key: "aisle", label: "Aisle · route", value: (r) => `${r.aisle} · ${r.route_id}` },
    { key: "flagged_clock", label: "Missing at", render: (r) => <span className="tabular">{r.flagged_clock}</span> },
    {
      key: "searches",
      label: "Searches",
      value: (r) => r.searches.length,
      render: (r) =>
        r.searches.length === 0 ? (
          <span className="muted">none</span>
        ) : (
          <span title={r.searches.map((s) => `${s.clock}: ${s.bags.join(", ")} (${s.by})`).join("\n")}>
            {r.searches.length} · {r.searches.map((s) => s.bags.map(bagLabel).join(", ")).join(" | ")}
          </span>
        ),
    },
    { key: "status", label: "Outcome", value: (r) => r.status, render: (r) => <Outcome status={r.status} /> },
    { key: "resolution", label: "Resolution", value: (r) => r.resolution ?? "", render: (r) => <span className="v24-wrap">{r.resolution ?? "—"}</span> },
    { key: "resolved_clock", label: "Resolved", render: (r) => <span className="tabular">{r.resolved_clock ?? "—"}</span> },
  ];
  return <DataTable testId="mp-resolved" columns={cols} rows={rows} rowKey={(r) => r.id} empty="Nothing resolved yet." maxHeight={420} />;
}
