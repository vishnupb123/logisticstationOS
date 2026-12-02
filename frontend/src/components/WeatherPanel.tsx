// Weather updates & forecast (v2.2) for the linehaul network: the station's
// conditions now and hour by hour, the two ferry crossings' sea state and
// sailing risk every 3 h with their next sailings, and the active warnings.
// Everything is from the synthetic weather model — not a live forecast — and
// the sailing / delay risk is a proposed heuristic, labelled prediction.
import type { CrossingForecast, WeatherView } from "../api/runtimeV2";
import { SevChip, SevIcon } from "./TripBits";
import "./WeatherPanel.css";

const kph = (w: number, g: number) => `${w}/${g} km/h`;

export function WeatherPanel({ w }: { w: WeatherView }) {
  const st = w.station;
  return (
    <div className="wx" data-testid="weather-panel">
      <section className="wx__station" data-testid="weather-station">
        <div className="wx__now">
          <div className="wx__eyebrow">
            {st.code} · {st.label} · now {w.now}
          </div>
          <div className="wx__nowline">
            <strong className="wx__temp tabular">{Math.round(st.now.temp_c)}°C</strong>
            <span>
              <strong>{st.now.condition}</strong>
              <span className="muted tabular">
                {" "}
                · wind/gust {kph(st.now.wind_kph, st.now.gust_kph)} · rain {st.now.rain_mm_h} mm/h · vis {st.now.visibility_km} km
              </span>
            </span>
            {st.now.severity > 0 && <SevChip severity={st.now.severity} label={st.now.severity_label} />}
          </div>
        </div>
        <ol className="wx__hours" aria-label="Station forecast, next hours">
          {st.hourly.map((h) => (
            <li key={h.offset_h} className={h.severity > 0 ? `wx__hour wx__hour--${h.severity}` : "wx__hour"}>
              <span className="tabular wx__clock">{h.clock}</span>
              <span className="wx__cond">
                {h.severity > 0 && <SevIcon severity={h.severity} />} {h.condition}
              </span>
              <span className="tabular">{Math.round(h.temp_c)}°C</span>
              <span className="tabular muted">{kph(h.wind_kph, h.gust_kph)}</span>
            </li>
          ))}
        </ol>
      </section>

      <div className="wx__crossings" data-testid="weather-crossings">
        {w.crossings.map((c) => (
          <Crossing key={c.crossing} c={c} />
        ))}
      </div>

      <section>
        <h3 className="page-section-title">Warnings ({w.warnings.length})</h3>
        {w.warnings.length === 0 ? (
          <p className="muted" style={{ fontSize: 13 }}>
            No weather warnings in the next hours.
          </p>
        ) : (
          <ul className="wx__warnings" data-testid="weather-warnings">
            {w.warnings.map((x, i) => (
              <li key={`${x.where}-${i}`}>
                <SevChip severity={x.severity} label={x.severity_label} /> <span>{x.text}</span>
              </li>
            ))}
          </ul>
        )}
      </section>
      <p className="muted wx__note" data-testid="weather-note">
        Synthetic weather model — not a live forecast. Sailing and delay risk are a proposed heuristic (prediction).
      </p>
    </div>
  );
}

function Crossing({ c }: { c: CrossingForecast }) {
  return (
    <section className="wx__crossing" data-testid="weather-crossing">
      <header className="wx__crossing-head">
        <strong>{c.crossing}</strong>
        <SevChip severity={c.now.risk_severity} label={c.now.sailing_risk} />
      </header>
      <div className="tabular wx__crossing-now">
        Now: <strong>{c.now.sea_state ?? "—"}</strong> sea{c.now.wave_m != null && <> · waves {c.now.wave_m} m</>} · {c.now.condition} ·{" "}
        {kph(c.now.wind_kph, c.now.gust_kph)}
      </div>
      <div className="table-scroll">
        <table className="wx__steps">
          <thead>
            <tr>
              <th>Time</th>
              <th>Sea</th>
              <th className="num">Waves</th>
              <th>Sailing risk</th>
            </tr>
          </thead>
          <tbody>
            {c.steps.map((s) => (
              <tr key={s.offset_h}>
                <td className="tabular">
                  {s.clock}
                  {s.offset_h > 0 && <span className="muted"> (+{s.offset_h}h)</span>}
                </td>
                <td>{s.sea_state ?? "—"}</td>
                <td className="num tabular">{s.wave_m != null ? `${s.wave_m} m` : "—"}</td>
                <td>
                  <SevChip severity={s.risk_severity} label={s.sailing_risk} />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="muted wx__sailings">
        Next sailings: <span className="tabular">{c.next_sailings.length ? c.next_sailings.join(" · ") : "—"}</span>
      </div>
    </section>
  );
}
