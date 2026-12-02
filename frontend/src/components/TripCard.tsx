// One linehaul as a trip card (v2.2): alerts on top, trip id + status, the
// next one or two stops with ETA / completed time and delta, "needed by",
// distance & duration, tractor / trailer and the weather risk (prediction).
import { Link } from "react-router-dom";
import type { TripSummary } from "../api/runtimeV2";
import { AlertStack, SevChip, SevIcon, StopTimeText, TripStatusPill } from "./TripBits";

export function TripCard({ t, n }: { t: TripSummary; n: number }) {
  const href = `/inbound/trips/${encodeURIComponent(t.trip_id)}`;
  const next = (t.next_stops ?? []).slice(0, 2);
  return (
    <article className="tcard">
      <AlertStack alerts={t.alerts ?? []} max={3} />
      <header className="tcard__head">
        <span className="tcard__n" aria-label={`Map marker ${n}`}>
          {n}
        </span>
        <Link to={href} className="tcard__id">
          {t.trip_id}
        </Link>
        <TripStatusPill status={t.status} />
        {t.watched && <span className="pill pill--info">Watched</span>}
      </header>
      <div className="tcard__seq muted">{t.facility_sequence ?? t.origin}</div>
      {next.length > 0 && (
        <ol className="tcard__stops">
          {next.map((s) => (
            <li key={s.seq}>
              <span className="tcard__stopn">{s.seq}</span>
              <strong>{s.code}</strong> <StopTimeText t={s.arrival} />
            </li>
          ))}
        </ol>
      )}
      <div className="tcard__meta tabular">
        {t.needed_by && (
          <span className={t.needed_by.at_risk ? "tcard__needed tcard__needed--risk" : "tcard__needed"}>
            {t.needed_by.at_risk && <SevIcon severity={2} />}
            Needed by: {t.needed_by.label} {t.needed_by.clock}
            {t.needed_by.at_risk && <span className="sr-only"> (at risk)</span>}
          </span>
        )}
        {t.distance_km != null && (
          <span>
            {t.distance_km.toLocaleString()} km{t.duration ? ` • ${t.duration}` : ""}
          </span>
        )}
      </div>
      <div className="tcard__meta tabular muted">
        <span>Tractor {t.tractor ?? "—"}</span>
        <span>Trailer {t.trailer ?? "—"}</span>
        {t.detached_trailer && <span className="pill pill--neutral">Detached trailer</span>}
      </div>
      {t.weather_risk && (
        <div className="tcard__wx">
          <SevChip severity={t.weather_risk.severity} label={`Weather ${t.weather_risk.level.toLowerCase()}`} />{" "}
          <span>{t.weather_risk.text}</span> <span className="tcard__ev">prediction</span>
        </div>
      )}
    </article>
  );
}
