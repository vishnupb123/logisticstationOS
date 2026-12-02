// Linehaul map on a real basemap (OpenStreetMap tiles) carrying fictional
// facilities and trips from the truckfile. Either one trip — its legs (ferry
// legs dashed), stops and current position — or every trip's position and
// route. Positions follow each trip's announced ETA, never a live feed.
import L from "leaflet";
import "leaflet/dist/leaflet.css";
import { useEffect, useRef, useState } from "react";
import type { TripDetail, TripMapInfo, TripSummary, WeatherView } from "../api/runtimeV2";
import "./TripMap.css";

const STATUS_CLASS: Record<string, string> = {
  "On ferry": "ferry",
  "Waiting for sailing": "wait",
  Stopped: "wait",
  "In-Transit": "road",
  "Pending Depart": "pending",
  Arriving: "road",
};

function placeIcon(type: string) {
  const cls =
    type === "Delivery station" ? "tmap-pin tmap-pin--station" : type === "Ferry port" ? "tmap-pin tmap-pin--port" : "tmap-pin tmap-pin--place";
  return L.divIcon({ className: cls, iconSize: type === "Delivery station" ? [16, 16] : [12, 12] });
}

function truckIcon(status: string, label?: string) {
  const cls = `tmap-truck tmap-truck--${STATUS_CLASS[status] ?? "road"}`;
  return L.divIcon({
    className: cls,
    html: label ? `<span>${label}</span>` : "",
    iconSize: [22, 22],
    iconAnchor: [11, 11],
  });
}

const SEV_NAME = ["none", "advisory", "warning", "severe"] as const;
const sevName = (n: number) => SEV_NAME[Math.max(0, Math.min(3, n))];
const esc = (s: string) => s.replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c] as string);

export function TripMap({
  map,
  trip,
  trips,
  weather,
  onSelect,
  height = 420,
  testId,
}: {
  map: TripMapInfo;
  /** One trip: draw its legs, stops and position. */
  trip?: TripDetail;
  /** All trips: draw each trip's position and route. */
  trips?: TripSummary[];
  /** Synthetic weather overlay: systems per 3 h step, drawn under the trips. */
  weather?: WeatherView;
  onSelect?: (tripId: string) => void;
  height?: number;
  testId?: string;
}) {
  const el = useRef<HTMLDivElement>(null);
  const lmap = useRef<L.Map | null>(null);
  const layer = useRef<L.LayerGroup | null>(null);
  const wxLayer = useRef<L.LayerGroup | null>(null);
  const fitted = useRef<string | null>(null);
  const [showWx, setShowWx] = useState(true);
  const [step, setStep] = useState(0);
  const select = useRef(onSelect);
  useEffect(() => {
    select.current = onSelect;
  });

  // create the map once
  useEffect(() => {
    if (!el.current || lmap.current) return;
    const m = L.map(el.current, { zoomControl: true, attributionControl: true, scrollWheelZoom: false }).setView(
      [map.center.lat, map.center.lon],
      map.zoom,
    );
    L.tileLayer(map.tiles, { maxZoom: 18, attribution: map.attribution }).addTo(m);
    const places = L.layerGroup().addTo(m);
    for (const p of map.places) {
      L.marker([p.lat, p.lon], { icon: placeIcon(p.type), keyboard: false })
        .bindTooltip(`<strong>${p.code}</strong><br/>${p.label} · ${p.type}`, { direction: "top" })
        .addTo(places);
    }
    // weather sits in its own pane above the tiles but under trips & legs
    const wxPane = m.createPane("wx");
    wxPane.style.zIndex = "350";
    wxLayer.current = L.layerGroup().addTo(m);
    layer.current = L.layerGroup().addTo(m);
    lmap.current = m;
    return () => {
      m.remove();
      lmap.current = null;
      layer.current = null;
      wxLayer.current = null;
      // a fresh map (e.g. StrictMode's dev re-mount) must be fitted again
      fitted.current = null;
    };
    // the basemap geometry never changes within a page
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // redraw trips / legs on every update
  useEffect(() => {
    const m = lmap.current;
    const g = layer.current;
    if (!m || !g) return;
    g.clearLayers();
    const bounds: L.LatLngExpression[] = [];
    if (trip) {
      for (const leg of trip.legs) {
        const line = L.polyline(leg.path as L.LatLngExpression[], {
          className: leg.mode === "ferry" ? "tmap-leg tmap-leg--ferry" : "tmap-leg",
          weight: 4,
          dashArray: leg.mode === "ferry" ? "8 8" : undefined,
        }).bindTooltip(`${leg.from} → ${leg.to} (${leg.mode}) · expected ${leg.expected_depart}–${leg.expected_arrive}`);
        line.addTo(g);
        bounds.push(...(leg.path as L.LatLngExpression[]));
      }
      if (trip.position) {
        L.marker([trip.position.lat, trip.position.lon], { icon: truckIcon(trip.status), zIndexOffset: 1000 })
          .bindTooltip(`${trip.trip_id}: ${trip.status}${trip.location ? ` · ${trip.location}` : ""} · ETA ${trip.eta}`, {
            permanent: true,
            direction: "top",
            offset: [0, -12],
            className: "tmap-tip",
          })
          .addTo(g);
        bounds.push([trip.position.lat, trip.position.lon]);
      }
    }
    if (trips) {
      trips.forEach((t, i) => {
        for (const path of t.legs ?? []) {
          L.polyline(path as L.LatLngExpression[], { className: "tmap-route", weight: 2, opacity: 0.45 }).addTo(g);
        }
        if (!t.position || ["Arrived", "In Yard", "Unloading", "Cancelled"].includes(t.status)) return;
        const mk = L.marker([t.position.lat, t.position.lon], { icon: truckIcon(t.status, String(i + 1)) })
          .bindTooltip(`${i + 1}. ${t.trip_id} · ${t.status}${t.location ? ` · ${t.location}` : ""} · ETA ${t.eta}`, { direction: "top" })
          .addTo(g);
        mk.on("click", () => select.current?.(t.trip_id));
        bounds.push([t.position.lat, t.position.lon]);
      });
    }
    // fit once per trip / view, so polling doesn't fight the user's pan & zoom
    const key = trip ? trip.trip_id : "all";
    if (fitted.current !== key && bounds.length) {
      for (const p of map.places) if (p.type === "Delivery station") bounds.push([p.lat, p.lon]);
      m.fitBounds(L.latLngBounds(bounds), { padding: [36, 36], maxZoom: 9 });
      fitted.current = key;
    }
  }, [trip, trips, map.places]);

  // weather overlay: systems at the chosen step (truck positions stay "now")
  const steps = weather?.steps ?? [];
  const cur = steps.find((x) => x.offset_h === step) ?? steps[0];
  useEffect(() => {
    const g = wxLayer.current;
    if (!g) return;
    g.clearLayers();
    if (!weather || !showWx || !cur) return;
    for (const sys of cur.systems) {
      const name = sevName(sys.severity);
      L.circle([sys.lat, sys.lon], {
        pane: "wx",
        radius: sys.radius_km * 1000,
        className: `tmap-wx tmap-wx--${name} tmap-wx--${sys.observed ? "observed" : "forecast"}`,
        weight: 2,
        dashArray: sys.observed ? undefined : "6 6",
        interactive: true,
      })
        .bindTooltip(
          `<strong>${esc(sys.label)}</strong> · ${esc(sys.severity_label)}<br/>` +
            `${sys.observed ? "Observed" : "Forecast"} at ${esc(cur.clock)}` +
            (sys.heading ? ` · moving ${esc(sys.heading)} ${sys.speed_kph} km/h` : "") +
            `<br/>until ${esc(sys.until)}`,
          { sticky: true },
        )
        .addTo(g);
    }
    // ferry crossings tinted by sailing risk at the chosen step
    for (const c of weather.crossings) {
      const st = c.steps.find((x) => x.offset_h === cur.offset_h) ?? c.now;
      if (!c.path?.length) continue;
      L.polyline(c.path as L.LatLngExpression[], {
        pane: "wx",
        className: `tmap-crossing tmap-crossing--${sevName(st.risk_severity)}`,
        weight: 10,
        interactive: true,
      })
        .bindTooltip(
          `<strong>${esc(c.crossing)}</strong> at ${esc(st.clock)}<br/>${esc(st.sea_state ?? "—")} sea` +
            (st.wave_m != null ? ` · waves ${st.wave_m} m` : "") +
            `<br/>${esc(st.sailing_risk)}`,
          { sticky: true },
        )
        .addTo(g);
    }
  }, [weather, showWx, cur]);

  return (
    <div className="tmap">
      {weather && (
        <div className="tmap__wxbar" role="group" aria-label="Weather overlay">
          <label className="tmap__wxtoggle">
            <input type="checkbox" checked={showWx} onChange={(e) => setShowWx(e.target.checked)} data-testid="wx-toggle" /> Weather
          </label>
          <div className="seg" role="group" aria-label="Forecast step">
            {steps.map((x) => (
              <button
                key={x.offset_h}
                type="button"
                aria-pressed={cur?.offset_h === x.offset_h}
                disabled={!showWx}
                onClick={() => setStep(x.offset_h)}
                data-testid={`wx-step-${x.offset_h}`}
                title={`Weather at ${x.clock}`}
              >
                {x.offset_h === 0 ? "Now" : `+${x.offset_h}h`}
              </button>
            ))}
          </div>
          {showWx && cur && (
            <span className="muted tabular" data-testid="wx-step-label">
              {cur.offset_h === 0 ? "Weather now" : `Forecast ${cur.clock}`} · {cur.systems.length} system{cur.systems.length === 1 ? "" : "s"} · trucks
              shown now
            </span>
          )}
        </div>
      )}
      <div
        ref={el}
        className="tmap__leaflet"
        style={{ height }}
        role="region"
        aria-label={trip ? `Map of trip ${trip.trip_id}` : "Map of inbound linehauls"}
        data-testid={testId}
      />
      <div className="tmap__legend" aria-hidden="true">
        <span>
          <i className="tmap-pin tmap-pin--station" /> Station
        </span>
        <span>
          <i className="tmap-pin tmap-pin--place" /> Sort centre / cross-dock
        </span>
        <span>
          <i className="tmap-pin tmap-pin--port" /> Ferry port
        </span>
        <span>
          <i className="tmap-line tmap-line--ferry" /> Ferry leg
        </span>
        <span>
          <i className="tmap-line" /> Road leg
        </span>
        {weather && (
          <>
            <span>
              <i className="tmap-wxkey tmap-wxkey--advisory" /> Advisory
            </span>
            <span>
              <i className="tmap-wxkey tmap-wxkey--warning" /> Warning
            </span>
            <span>
              <i className="tmap-wxkey tmap-wxkey--severe" /> Severe weather
            </span>
            <span>
              <i className="tmap-wxkey tmap-wxkey--dashed" /> Forecast (dashed) / observed (solid)
            </span>
            <span>
              <i className="tmap-line tmap-line--ok" />
              <i className="tmap-line tmap-line--risk" /> Crossing: normal sailings → disruption likely
            </span>
          </>
        )}
      </div>
    </div>
  );
}
