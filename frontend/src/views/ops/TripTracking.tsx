// Trip tracking (v2.1, restructured v2.2): one inbound linehaul laid out like a
// carrier trip tool — alerts and status up top, the map (with the synthetic
// weather overlay), a card per stop (arrival / dock / departure, equipment,
// load, weather at that stop), a details table, weather along the route, then
// legs and timeline. Positions follow the trip's latest announced ETA as the
// station sees it; it is not a live tracking feed. Polled at 1 s.
import type { ReactNode } from "react";
import { Link, useParams } from "react-router-dom";
import { useStation } from "../../api/runtime";
import { type TripDetail, type TripStop, useTrip, useWeather, type WeatherView } from "../../api/runtimeV2";
import { Card } from "../../components/Card";
import { type Column, DataTable } from "../../components/DataTable";
import { DataSourceBadge } from "../../components/DataSourceBadge";
import { DataUpdated } from "../../components/DataUpdated";
import { PageHeader } from "../../components/PageHeader";
import { ErrorState, LoadingState } from "../../components/QueryStates";
import { AlertStack, SevChip, SevIcon, StopTimeText, TripStatusPill } from "../../components/TripBits";
import { TripMap } from "../../components/TripMap";
import { ActButton, Pill, Stat, StatRow } from "../../components/live";
import "./TripTracking.css";

export function TripTracking() {
  const { tripId } = useParams();
  const q = useTrip(tripId);
  const wx = useWeather(12);
  const live = useStation();
  return (
    <div>
      <PageHeader
        eyebrow="Inbound · trip tracking"
        title={`Trip ${tripId ?? ""}`}
        badges={<DataSourceBadge kind="simulated" />}
        actions={
          <Link className="button button--sm" style={{ textDecoration: "none" }} to="/inbound?tab=linehauls" data-testid="trip-back">
            ← Linehauls
          </Link>
        }
      >
        Where this linehaul is, its stops, the weather along its route, and when it is expected at the station.
      </PageHeader>
      {q.isLoading && <LoadingState />}
      {q.error && <ErrorState error={q.error} />}
      {q.data && <Body t={q.data} weather={wx.data} clock={live.data?.snapshot.clock} />}
    </div>
  );
}

function Body({ t, weather, clock }: { t: TripDetail; weather: WeatherView | undefined; clock: string | undefined }) {
  const legCols: Column<TripDetail["legs"][number]>[] = [
    { key: "leg", label: "Leg", value: (l) => `${l.from} → ${l.to}` },
    { key: "mode", label: "Mode", render: (l) => <Pill value={l.mode === "ferry" ? "planned" : "neutral"} label={l.mode === "ferry" ? "Ferry" : "Road"} /> },
    { key: "km", label: "km", num: true, value: (l) => (l.km != null ? l.km.toLocaleString() : "—") },
    { key: "planned_depart", label: "Planned depart" },
    { key: "planned_arrive", label: "Planned arrive" },
    {
      key: "expected_depart",
      label: "Expected depart",
      render: (l) => <span className={l.expected_depart !== l.planned_depart ? "late" : undefined}>{l.expected_depart}</span>,
    },
    {
      key: "expected_arrive",
      label: "Expected arrive",
      render: (l) => <span className={l.expected_arrive !== l.planned_arrive ? "late" : undefined}>{l.expected_arrive}</span>,
    },
  ];
  const delayed = t.known_delay_minutes > 0;
  return (
    <div className="stack" data-testid="trip-tracking">
      <section className="trip-head">
        <div className="toolbar-inline" data-testid="trip-header">
          <TripStatusPill status={t.status} />
          <span className="tabular">
            ETA <strong data-testid="trip-eta">{t.eta}</strong>
            {t.planned_arrival && t.planned_arrival !== t.eta && <span className="muted"> (planned {t.planned_arrival})</span>}
          </span>
          {delayed && (
            <span className="risk-flag" data-testid="trip-delay">
              <span aria-hidden>▲</span> Known delay +{Math.round(t.known_delay_minutes)} min
            </span>
          )}
          {t.watched && <Pill value="en_route" label="On watch list" />}
          <ActButton
            action={{ kind: "watch_trip", target: t.trip_id }}
            label={t.watched ? "Remove from watch list" : "Add to watch list"}
            testId="trip-watch"
          />
        </div>
        <div className="trip-head__meta tabular">
          <span className={t.needed_by.at_risk ? "trip-needed trip-needed--risk" : "trip-needed"}>
            {t.needed_by.at_risk && <SevIcon severity={2} />}
            Needed by: {t.needed_by.label} {t.needed_by.clock}
            {t.needed_by.at_risk && " — at risk"}
          </span>
          <span>
            {t.distance_km.toLocaleString()} km • {t.duration}
          </span>
          <span className="muted trip-head__seq">{t.details.facility_sequence}</span>
          {t.detached_trailer && <span className="pill pill--neutral">Detached trailer</span>}
        </div>
        {t.alerts.length > 0 ? (
          <AlertStack alerts={t.alerts} max={3} testId="trip-alerts" />
        ) : (
          <p className="muted" style={{ fontSize: 12, margin: 0 }} data-testid="trip-alerts">
            No alerts for this trip.
          </p>
        )}
      </section>
      <StatRow>
        <Stat label="Location" value={<span className="trip-stat-text">{t.location ?? "—"}</span>} />
        <Stat label="Origin" value={t.origin} sub={t.via_ferry ? `via ferry${t.ferry_sailing ? ` · ${t.ferry_sailing}` : ""}` : "road only"} />
        <Stat label="Volume" value={t.volume?.toLocaleString() ?? "—"} sub={`${t.containers ?? "—"} containers`} />
        <Stat label="Door / unload seq." value={`${t.door ?? "—"} / ${t.unload_sequence ?? "—"}`} />
        <Stat
          label="Tractor / trailer"
          value={<span className="trip-stat-text">{t.tractor ?? "—"}</span>}
          sub={`trailer ${t.trailer ?? "—"} · ${t.operator_type === "team" ? "team drivers" : "single driver"}`}
        />
      </StatRow>
      <div className="trip-grid">
        <Card title={t.day === "tomorrow" ? "Map — tomorrow's truckfile" : "Map"}>
          <TripMap map={t.map} trip={t} weather={weather} testId="trip-map" height={420} />
        </Card>
        <Details t={t} />
      </div>
      <Card title={`Stops (${t.stops.length})`}>
        <ol className="stops" data-testid="trip-stops">
          {t.stops.map((s) => (
            <StopCard key={s.seq} s={s} />
          ))}
        </ol>
        <p className="muted stops__legend">
          Source tags: <strong>A</strong> = automatic (geofence) · <strong>M</strong> = manual entry · <strong>Y</strong> = yard gate scan
          — observed labels, inferred meaning. Sch. = scheduled.
        </p>
      </Card>
      <div className="grid-2">
        <RouteWeather t={t} />
        <Card title={`Issues (${t.issues.length})`}>
          {t.issues.length === 0 ? (
            <p className="muted" style={{ fontSize: 13 }}>
              No issues reported for this trip.
            </p>
          ) : (
            <ul data-testid="trip-issues" className="trip-issues">
              {t.issues.map((x, i) => (
                <li key={i}>
                  <Pill value="planned" label={x.kind.replace(/_/g, " ")} /> {x.detail ?? x.text}
                </li>
              ))}
            </ul>
          )}
        </Card>
      </div>
      <Card title="Legs">
        <DataTable testId="trip-legs-table" columns={legCols} rows={t.legs} rowKey={(l) => `${l.from}-${l.to}`} maxHeight={320} />
      </Card>
      <Card title="Timeline">
        <DataTable
          testId="trip-timeline"
          columns={[
            { key: "clock", label: "Time" },
            { key: "event", label: "Event" },
            { key: "place", label: "Place" },
            { key: "duration_minutes", label: "Duration", num: true, value: (e) => (e.duration_minutes ? `${e.duration_minutes} min` : "—") },
          ]}
          rows={t.timeline}
          rowKey={(e) => `${e.minute ?? e.clock}-${e.event}-${e.place}`}
          maxHeight={320}
          empty="Nothing has happened on this trip yet."
        />
      </Card>
      <p className="muted" style={{ fontSize: 12 }} data-testid="trip-note">
        {t.note}
      </p>
      <DataUpdated clock={clock} />
    </div>
  );
}

const STATE_LABEL: Record<NonNullable<TripStop["state"]>, string> = {
  completed: "Completed",
  current: "Current",
  upcoming: "Upcoming",
};

function StopCard({ s }: { s: TripStop }) {
  const state = s.state ?? "upcoming";
  const dock = s.dock;
  const handling = s.handling ? s.handling.charAt(0).toLowerCase() + s.handling.slice(1) : null;
  return (
    <li className={`stop stop--${state}`} aria-current={state === "current" ? "step" : undefined}>
      <header className="stop__head">
        <span className="stop__n">{s.seq}</span>
        <div className="stop__title">
          <strong>{s.code}</strong>
          <span className="muted">
            {s.label ? `${s.label} · ` : ""}
            {s.type}
          </span>
        </div>
        <span className={`stop__state stop__state--${state}`}>{STATE_LABEL[state]}</span>
      </header>

      <div className="stop__sec">
        <div className="stop__k">Arrival</div>
        {s.arrival ? (
          <>
            <StopTimeText t={s.arrival} actualWord="Arrived" />
            {s.arrival.scheduled && <div className="muted tabular">Sch. {s.arrival.scheduled}</div>}
          </>
        ) : (
          <span className="tabular">Planned {s.planned}</span>
        )}
      </div>

      <div className="stop__sec">
        <div className="stop__k">Dock</div>
        {dock ? (
          <>
            {dock.started ? (
              <div className="tabular">
                Started {dock.started}
                {dock.started_delta && <span className="muted"> ({dock.started_delta})</span>}
                {dock.finished && <> · Finished {dock.finished}</>}
              </div>
            ) : (
              <div className="tabular">
                Sch. Start {dock.scheduled_start ?? "—"} · Sch. Finish {dock.scheduled_finish ?? "—"}
              </div>
            )}
            {dock.started && (dock.scheduled_start || dock.scheduled_finish) && (
              <div className="muted tabular">
                Sch. {dock.scheduled_start ?? "—"}–{dock.scheduled_finish ?? "—"}
              </div>
            )}
            <div className="tabular">
              {dock.trailer_ready && <>Trailer ready {dock.trailer_ready} </>}
              {handling && <strong>({handling})</strong>}
              {dock.door != null && <> · Door {dock.door}</>}
              {dock.held_minutes ? <span className="late"> · held {dock.held_minutes} min</span> : null}
            </div>
          </>
        ) : (
          <div>{handling ? <strong>({handling})</strong> : <span className="muted">—</span>}</div>
        )}
      </div>

      <div className="stop__sec">
        <div className="stop__k">Departure</div>
        {s.departure ? (
          <>
            <StopTimeText t={s.departure} actualWord="Departed" />
            {s.departure.scheduled && <div className="muted tabular">Sch. {s.departure.scheduled}</div>}
          </>
        ) : (
          <span className="muted">—</span>
        )}
      </div>

      <div className="stop__foot">
        <div className="stop__equip tabular">
          <span>
            <span className="stop__ico">Tractor</span> {s.tractor ?? "—"}
          </span>
          <span>
            <span className="stop__ico">Trailer</span> {s.trailer ?? "—"}
          </span>
        </div>
        {s.load && (
          <span className="stop__load tabular" title="Packages · weight · volume">
            #: {s.load.packages.toLocaleString()} · W: {s.load.weight_kg.toLocaleString()} kg · V: {s.load.volume_m3} m³
          </span>
        )}
        {s.weather && (
          <div className="stop__wx">
            {s.weather.severity > 0 && <SevIcon severity={s.weather.severity} />}
            <span>
              {s.weather.kind === "observed" ? "Observed" : "Forecast"} at arrival ({s.weather.at}):{" "}
              <strong>{s.weather.condition}</strong> · {s.weather.wind_kph}/{s.weather.gust_kph} km/h
              {s.weather.rain_mm_h > 0 && ` · ${s.weather.rain_mm_h} mm/h`} · {Math.round(s.weather.temp_c)}°C
            </span>
          </div>
        )}
      </div>
    </li>
  );
}

function Details({ t }: { t: TripDetail }) {
  const d = t.details;
  const rows: [string, ReactNode][] = [
    ["Contract type", d.contract_type],
    ["Contract ID", d.contract_id],
    ["Carrier", d.carrier],
    ["Carrier group", d.carrier_group],
    ["Tender status", d.tender_status],
    ["Operator type", t.operator_type === "team" ? "Team drivers" : "Single driver"],
    ["Transport plan", d.transport_plan],
    ["Lane", d.lane],
    ["Facility sequence", d.facility_sequence],
    ["Ferry booking", d.ferry_booking ?? "—"],
    ["Drivers", d.drivers.length ? d.drivers.join(", ") : "—"],
    ["Manifest", `${d.manifest_requests} request${d.manifest_requests === 1 ? "" : "s"}`],
    ["Documents", d.documents.length ? d.documents.join(" · ") : "—"],
    ["Total cost", d.total_cost != null ? d.total_cost.toLocaleString() : "—"],
  ];
  return (
    <Card title="Details" actions={<span className="pill pill--neutral">{d.provenance}</span>}>
      <table className="trip-details" data-testid="trip-details">
        <tbody>
          {rows.map(([k, v]) => (
            <tr key={k}>
              <th scope="row">{k}</th>
              <td>{v}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="muted" style={{ fontSize: 11, margin: "6px 0 0" }}>
        Synthetic display attributes derived from the trip id — not carrier data.
      </p>
    </Card>
  );
}

function RouteWeather({ t }: { t: TripDetail }) {
  const { risk, worst, alerts } = t.weather;
  return (
    <Card title="Weather along route">
      <div className="route-wx" data-testid="trip-weather">
        {risk ? (
          <div className="route-wx__risk">
            <SevChip severity={risk.severity} label={`Risk: ${risk.level}`} /> <span>{risk.text}</span>
            <span className="tag-ev">prediction · proposed heuristic</span>
          </div>
        ) : (
          <p className="muted" style={{ margin: 0 }}>
            No weather risk predicted on this route.
          </p>
        )}
        {worst && (
          <div className="muted tabular route-wx__worst">
            Worst on route ({worst.observed ? "observed" : "forecast"} {worst.clock}): <strong className="route-wx__strong">{worst.condition}</strong> ·
            wind/gust {worst.wind_kph}/{worst.gust_kph} km/h
            {worst.wave_m != null && ` · waves ${worst.wave_m} m`} · vis {worst.visibility_km} km
          </div>
        )}
        {alerts.length > 0 && <AlertStack alerts={alerts} max={5} />}
        <p className="muted" style={{ fontSize: 11, margin: 0 }}>
          Synthetic weather model — not a live forecast. Weather never changes the announced ETA.
        </p>
      </div>
    </Card>
  );
}
