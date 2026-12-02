"""Weather updates & forecast for the linehaul network (v2.2, synthetic).

There is no live weather feed: weather comes from a seeded set of moving
weather systems (rain bands, wind, fog, gales) drawn over the Irish Sea
region the tracking map uses. Each system has a centre that drifts with time,
a radius and an intensity envelope; conditions at any point and minute are the
sum of a mild seasonal baseline plus every system covering that point.

Information discipline:
* The *forecast* is public knowledge — anyone (agents included) may read it.
  It is generated from its own RNG stream (``weather:``) and never reads the
  twin's hidden truth (true ferry delays, unrevealed disruptions).
* A scenario that is *about* weather (a ferry delay whose reason is weather)
  places a gale over that crossing. The gale is in the forecast from the start,
  consistent with the delay already being partly announced at minute 0.
* The twin's ``weather`` disruption (delivery-failure multiplier) is unknown in
  advance; it appears here only once it has happened, as an *observed* system
  over the station.
* Weather never changes a trip's known ETA. The delay risk derived from it is a
  ``prediction`` from a ``proposed`` heuristic (wind/wave thresholds below) —
  not a documented rule.
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass
from typing import TYPE_CHECKING

from app.simulation.station_ops.model import clock

if TYPE_CHECKING:  # pragma: no cover
    from app.simulation.station_ops.model import StationOpsTwin

SOURCE_NOTE = (
    "Synthetic weather model (seeded moving weather systems) — not a live forecast. "
    "Delay risk is a proposed heuristic, labelled prediction."
)

#: severity -> label (status palette: 1 warning, 2 serious, 3 critical)
SEVERITY = {0: "None", 1: "Advisory", 2: "Warning", 3: "Severe"}

#: Proposed thresholds (not documented — see OPEN_QUESTIONS Q24).
WAVE_POSSIBLE_DELAY_M = 2.5
WAVE_DISRUPTION_M = 4.0
WIND_ROAD_SLOW_KPH = 50.0
GUST_HIGH_SIDED_KPH = 80.0

KINDS = {
    # kind: (label, severity, wind, gust, rain mm/h, visibility km)
    "rain": ("Moderate wind and rain", 1, 35, 55, 3.0, 8.0),
    "heavy_rain": ("Heavy rain", 2, 40, 65, 8.0, 4.0),
    "wind": ("Strong wind", 2, 55, 85, 1.0, 10.0),
    "fog": ("Fog", 1, 8, 15, 0.0, 0.4),
    "gale": ("Gale-force wind and rain", 3, 75, 105, 6.0, 3.0),
}

#: Label at the edge of a system (conditions below the system's own severity).
_SOFTER = {
    "rain": "Light rain",
    "heavy_rain": "Rain",
    "wind": "Gusty wind",
    "fog": "Mist",
    "gale": "Strong wind and rain",
}


@dataclass(frozen=True)
class WeatherSystem:
    id: str
    kind: str
    lat0: float
    lon0: float
    vlat: float  # degrees per hour
    vlon: float
    radius_km: float
    start: float  # minute (today's clock; tomorrow = +1440)
    end: float
    observed: bool = False

    @property
    def label(self) -> str:
        return KINDS[self.kind][0]

    @property
    def severity(self) -> int:
        return KINDS[self.kind][1]

    def center(self, minute: float) -> tuple[float, float]:
        h = (minute - self.start) / 60
        return self.lat0 + self.vlat * h, self.lon0 + self.vlon * h

    def strength(self, minute: float) -> float:
        """0..1 intensity envelope: ramps up over the first hour, down over the last."""
        if minute < self.start or minute > self.end:
            return 0.0
        ramp = 60.0
        return max(0.0, min(1.0, (minute - self.start) / ramp, (self.end - minute) / ramp))


def haversine_km(a: tuple[float, float], b: tuple[float, float]) -> float:
    r = 6371.0
    la1, lo1, la2, lo2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = (
        math.sin((la2 - la1) / 2) ** 2
        + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    )
    return 2 * r * math.asin(math.sqrt(h))


def _crossing_mid(tw: StationOpsTwin, origin: str) -> tuple[float, float] | None:
    from app.simulation.station_ops.plan import PORT_PAIRS
    from app.simulation.station_ops.tracking import PLACES

    pair = PORT_PAIRS.get(origin)
    if not pair:
        return None
    a, b = PLACES[pair[0]], PLACES[pair[1]]
    return (a["lat"] + b["lat"]) / 2, (a["lon"] + b["lon"]) / 2


def _static_systems(tw: StationOpsTwin) -> list[WeatherSystem]:
    cached = getattr(tw, "_weather_systems", None)
    if cached is not None:
        return cached
    cfg = tw.config
    rng = random.Random(f"weather:{cfg.seed}:{cfg.ofd_date.isoformat()}")
    out: list[WeatherSystem] = []
    # background Atlantic weather drifting east-north-east across the region,
    # spanning yesterday evening to tomorrow evening. Capped below the ferry
    # disruption threshold — only a scenario about weather brings a gale.
    for i in range(rng.randint(3, 5)):
        kind = rng.choices(("rain", "heavy_rain", "wind", "fog"), (5, 2, 2, 2))[0]
        start = rng.uniform(-360, 2100)
        dur = rng.uniform(300, 720) if kind != "fog" else rng.uniform(150, 300)
        if kind == "fog":  # sits over a coast, barely moves
            lat0, lon0 = rng.choice(((53.33, -6.0), (52.2, -6.2), (53.3, -4.8)))
            vlat, vlon, radius = (
                rng.uniform(-0.01, 0.01),
                rng.uniform(0.0, 0.03),
                rng.uniform(25, 45),
            )
        else:
            lat0, lon0 = rng.uniform(52.0, 54.6), rng.uniform(-9.6, -7.6)
            vlat, vlon = rng.uniform(0.0, 0.08), rng.uniform(0.25, 0.45)
            radius = rng.uniform(55, 110)
        out.append(
            WeatherSystem(
                id=f"WX-{i + 1}",
                kind=kind,
                lat0=round(lat0, 3),
                lon0=round(lon0, 3),
                vlat=round(vlat, 3),
                vlon=round(vlon, 3),
                radius_km=round(radius),
                start=round(start),
                end=round(start + dur),
            )
        )
    # a scenario about weather on a crossing: a gale parked over that crossing
    stormy = sorted(
        {
            p.origin
            for p in cfg.linehauls
            if p.via_ferry and p.delay_reason and "weather" in p.delay_reason.lower()
        }
    )
    for k, origin in enumerate(stormy):
        mid = _crossing_mid(tw, origin)
        if mid is None:
            continue
        out.append(
            WeatherSystem(
                id=f"WX-G{k + 1}",
                kind="gale",
                lat0=round(mid[0] - 0.25, 3),
                lon0=round(mid[1] - 0.55, 3),
                vlat=0.03,
                vlon=0.09,
                radius_km=110,
                start=-240,
                end=480,
            )
        )
    tw._weather_systems = out  # type: ignore[attr-defined]
    return out


def systems(tw: StationOpsTwin) -> list[WeatherSystem]:
    """Forecast systems plus anything observed over the station so far."""
    from app.simulation.station_ops.tracking import PLACES

    out = list(_static_systems(tw))
    now_s = tw.env.now
    st = PLACES["STATION"]
    for i, d in enumerate(getattr(tw, "disruptions_seen", [])):
        if d.get("kind") != "weather" or d["from"] > now_s:
            continue
        start = d["from"] / 60
        out.append(
            WeatherSystem(
                id=f"WX-OBS{i + 1}",
                kind="heavy_rain",
                lat0=st["lat"],
                lon0=st["lon"],
                vlat=0.0,
                vlon=0.0,
                radius_km=40,
                start=start - 60,  # full strength from the moment it is seen
                end=max(start + 240, d["to"] / 60),
                observed=True,
            )
        )
    return out


def _baseline(tw: StationOpsTwin, minute: float) -> dict:
    """Mild late-autumn baseline: a breezy, cool, dry day."""
    seed = tw.config.seed
    base_wind = 14 + (seed * 7) % 9
    hour = (minute / 60) % 24
    temp = 7.0 + 3.5 * math.sin((hour - 9) / 24 * 2 * math.pi)
    return {"wind": base_wind, "gust": base_wind * 1.6, "rain": 0.0, "vis": 20.0, "temp": temp}


def _is_sea(lat: float, lon: float) -> bool:
    """Crude sea mask for the Irish Sea box between the two coasts."""
    return -6.05 < lon < -4.75 and 51.6 < lat < 54.4


def conditions_at(
    tw: StationOpsTwin, lat: float, lon: float, minute: float, *, sea: bool | None = None
) -> dict:
    b = _baseline(tw, minute)
    wind, gust, rain, vis = b["wind"], b["gust"], b["rain"], b["vis"]
    src, best = None, 0.0
    for s in systems(tw):
        k = s.strength(minute)
        if k <= 0:
            continue
        d = haversine_km((lat, lon), s.center(minute))
        if d >= s.radius_km:
            continue
        f = k * (1 - (d / s.radius_km) ** 2)
        _, sv, w, g, r, v = KINDS[s.kind]
        wind = max(wind, b["wind"] + (w - b["wind"]) * f)
        gust = max(gust, b["gust"] + (g - b["gust"]) * f)
        rain = max(rain, r * f)
        vis = min(vis, b["vis"] - (b["vis"] - v) * f)
        if f * sv > best:
            src, best = s, f * sv
    at_sea = _is_sea(lat, lon) if sea is None else sea
    wave = round(0.3 + (wind / 25) ** 1.5, 1) if at_sea else None
    # severity follows the conditions themselves (proposed thresholds)
    sev = (
        3
        if gust >= 90 or (wave or 0) >= WAVE_DISRUPTION_M
        else 2
        if gust >= 65 or rain >= 6 or vis < 1
        else 1
        if gust >= 45 or rain >= 2 or vis < 4
        else 0
    )
    if sev and src is not None:
        label = src.label if sev >= src.severity else _SOFTER[src.kind]
    else:
        src = src if sev else None
        label = "Rain showers" if rain > 0.5 else "Fog patches" if vis < 2 else "Dry, breezy"
    return {
        "condition": label,
        "severity": sev,
        "severity_label": SEVERITY[sev],
        "temp_c": round(b["temp"] - (1.5 if rain > 2 else 0), 1),
        "wind_kph": round(wind),
        "gust_kph": round(gust),
        "rain_mm_h": round(rain, 1),
        "visibility_km": round(vis, 1),
        "wave_m": wave,
        "system": src.id if src else None,
        "observed": bool(src and src.observed),
    }


def sea_state(wave: float | None) -> str | None:
    if wave is None:
        return None
    return (
        "Calm"
        if wave < 0.5
        else "Slight"
        if wave < 1.25
        else "Moderate"
        if wave < 2.5
        else "Rough"
        if wave < 4.0
        else "Very rough"
    )


def sailing_risk(wave: float | None) -> tuple[str, int]:
    """(label, severity) — proposed thresholds."""
    if wave is None or wave < WAVE_POSSIBLE_DELAY_M:
        return "Normal sailings", 0
    if wave < WAVE_DISRUPTION_M:
        return "Possible delays", 2
    return "Disruption likely", 3


def road_impact(c: dict) -> tuple[str | None, float]:
    """(note, speed factor) for a road segment under conditions c — proposed."""
    if c["gust_kph"] >= GUST_HIGH_SIDED_KPH:
        return "High-sided vehicle gust risk", 0.75
    if c["wind_kph"] >= WIND_ROAD_SLOW_KPH or c["rain_mm_h"] >= 6:
        return "Slower driving expected", 0.85
    if c["visibility_km"] < 1:
        return "Low visibility", 0.8
    if c["severity"] >= 1:
        return "Wet roads", 0.95
    return None, 1.0


# --- views --------------------------------------------------------------------------


def _fmt_dist(km: float) -> str:
    return f"{round(km / 5) * 5:.0f} km" if km >= 10 else f"{km:.0f} km"


def system_rows(tw: StationOpsTwin, minute: float) -> list[dict]:
    out = []
    for s in systems(tw):
        k = s.strength(minute)
        if k <= 0:
            continue
        lat, lon = s.center(minute)
        lat2, lon2 = s.center(minute + 60)
        out.append(
            {
                "id": s.id,
                "kind": s.kind,
                "label": s.label,
                "severity": s.severity,
                "severity_label": SEVERITY[s.severity],
                "lat": round(lat, 4),
                "lon": round(lon, 4),
                "radius_km": s.radius_km,
                "strength": round(k, 2),
                "heading": _heading((lat, lon), (lat2, lon2)) if (s.vlat or s.vlon) else None,
                "speed_kph": round(haversine_km((lat, lon), (lat2, lon2))),
                "until": clock(s.end),
                "observed": s.observed,
            }
        )
    return out


def _heading(a: tuple[float, float], b: tuple[float, float]) -> str:
    ang = math.degrees(math.atan2(b[1] - a[1], b[0] - a[0])) % 360
    return ("N", "NE", "E", "SE", "S", "SW", "W", "NW")[round(ang / 45) % 8]


def place_forecast(tw: StationOpsTwin, code: str, hours: int = 12) -> dict:
    from app.simulation.station_ops.tracking import PLACES

    p = PLACES[code]
    now = tw.now_minute
    sea = p["type"] == "Ferry port"
    cur = conditions_at(tw, p["lat"], p["lon"], now, sea=False)
    steps = []
    for h in range(1, hours + 1):
        m = now + 60 * h
        c = conditions_at(tw, p["lat"], p["lon"], m, sea=False)
        steps.append({"offset_h": h, "clock": clock(m), **c})
    return {
        "code": code,
        "label": p["label"],
        "type": p["type"],
        "lat": p["lat"],
        "lon": p["lon"],
        "now": cur,
        "hourly": steps,
        "worst": max([cur, *steps], key=lambda c: (c["severity"], c["gust_kph"])),
        "is_port": sea,
    }


def crossings(tw: StationOpsTwin, hours: int = 12) -> list[dict]:
    from app.simulation.station_ops.plan import FERRY_SAILINGS, PORT_PAIRS
    from app.simulation.station_ops.tracking import PLACES

    now = tw.now_minute
    out = []
    for origin, (a, b) in PORT_PAIRS.items():
        pa, pb = PLACES[a], PLACES[b]
        mid = ((pa["lat"] + pb["lat"]) / 2, (pa["lon"] + pb["lon"]) / 2)
        steps = []
        for h in range(0, hours + 1, 3):
            m = now + 60 * h
            c = conditions_at(tw, mid[0], mid[1], m, sea=True)
            risk, rsev = sailing_risk(c["wave_m"])
            steps.append(
                {
                    "offset_h": h,
                    "clock": clock(m),
                    "wave_m": c["wave_m"],
                    "sea_state": sea_state(c["wave_m"]),
                    "wind_kph": c["wind_kph"],
                    "gust_kph": c["gust_kph"],
                    "condition": c["condition"],
                    "sailing_risk": risk,
                    "risk_severity": rsev,
                }
            )
        sailings = [
            clock(m)
            for m in sorted(
                s + d for s in FERRY_SAILINGS.get(origin, ()) for d in (0, 1440) if s + d >= now
            )
        ]
        out.append(
            {
                "crossing": f"{a} → {b}",
                "from": a,
                "to": b,
                "now": steps[0],
                "steps": steps,
                "worst": max(steps, key=lambda s: (s["risk_severity"], s["wave_m"] or 0)),
                "next_sailings": sailings[:3],
                "path": [[pa["lat"], pa["lon"]], [pb["lat"], pb["lon"]]],
            }
        )
    return out


def _sample_route(
    legs: list[dict], now: float, pos: tuple[float, float] | None, place
) -> list[dict]:
    """Points along the remaining route with the time the trip expects to be
    there: a sample every ~10 km on each leg, plus every stop it waits at."""
    out: list[dict] = []
    dist = 0.0
    prev = pos
    for i, leg in enumerate(legs):
        a, b = place(leg["from"]), place(leg["to"])
        dep, arr = leg["expected_depart"], leg["expected_arrive"]
        if arr <= now:
            continue
        pa, pb = (a["lat"], a["lon"]), (b["lat"], b["lon"])
        if dep > now:  # waiting at the leg's start
            if prev is not None:
                dist += haversine_km(prev, pa)
            prev = pa
            out.append(
                {
                    "lat": pa[0],
                    "lon": pa[1],
                    "minute": max(now, dep),
                    "km": dist,
                    "mode": "stop",
                    "stop": a["code"],
                    "leg": i,
                }
            )
        span = haversine_km(pa, pb)
        n = max(2, int(span / 10))
        for j in range(1, n + 1):
            f = j / n
            m = dep + (arr - dep) * f
            if m <= now:
                continue
            p = (pa[0] + (pb[0] - pa[0]) * f, pa[1] + (pb[1] - pa[1]) * f)
            if prev is not None:
                dist += haversine_km(prev, p)
            prev = p
            out.append(
                {
                    "lat": p[0],
                    "lon": p[1],
                    "minute": m,
                    "km": dist,
                    "mode": leg["mode"],
                    "stop": b["code"] if j == n else None,
                    "leg": i,
                }
            )
    return out


def route_weather(
    tw: StationOpsTwin,
    legs: list[dict],
    now: float,
    pos: tuple[float, float] | None,
    *,
    clock_fn=clock,
    offset: float = 0.0,
) -> dict:
    """Weather alerts along a trip's remaining route (forecast at the time the
    trip expects to be at each point) and a proposed delay-risk estimate."""
    from app.simulation.station_ops.tracking import _place

    if not legs:
        return {"alerts": [], "risk": None, "worst": None, "segments": []}
    samples = _sample_route(legs, now, pos, _place)
    alerts: list[dict] = []
    seen: set[str] = set()
    extra = 0.0
    segments: list[dict] = []
    worst = None
    ferry_risk = None
    for k, s in enumerate(samples):
        sea = s["mode"] == "ferry"
        c = conditions_at(tw, s["lat"], s["lon"], s["minute"] + offset, sea=sea)
        if worst is None or (c["severity"], c["gust_kph"]) > (worst["severity"], worst["gust_kph"]):
            worst = {**c, "clock": clock_fn(s["minute"]), "lat": s["lat"], "lon": s["lon"]}
        if s["mode"] == "road" and k > 0:
            note, factor = road_impact(c)
            seg_min = s["minute"] - samples[k - 1]["minute"]
            if factor < 1:
                extra += max(0.0, seg_min) * (1 / factor - 1)
        if sea:
            risk, rsev = sailing_risk(c["wave_m"])
            if rsev and (ferry_risk is None or rsev > ferry_risk["severity"]):
                leg = legs[s["leg"]]
                ferry_risk = {
                    "severity": rsev,
                    "label": risk,
                    "wave_m": c["wave_m"],
                    "sea_state": sea_state(c["wave_m"]),
                    "crossing": f"{leg['from']} → {leg['to']}",
                }
        if c["severity"] == 0 or not c["system"]:
            continue
        key = c["system"]
        if key in seen:
            continue
        seen.add(key)
        if s["mode"] == "stop" or (k == 0 and s["km"] < 1):
            where = f"Starting at {s['stop']}" if s["mode"] == "stop" else "At current position"
        elif s["km"] < 3:
            where = "Now"
        else:
            where = f"In {_fmt_dist(s['km'])}"
        alerts.append(
            {
                "kind": "weather",
                "severity": c["severity"],
                "severity_label": c["severity_label"],
                "text": f"{c['condition']} ({where})",
                "condition": c["condition"],
                "where": where,
                "km_ahead": round(s["km"]),
                "clock": clock_fn(s["minute"]),
                "system": key,
                "observed": c["observed"],
                "evidence": "observation" if c["observed"] else "prediction",
            }
        )
        segments.append({"system": key, "lat": s["lat"], "lon": s["lon"]})
    if ferry_risk:
        alerts.insert(
            0,
            {
                "kind": "sea_state",
                "severity": ferry_risk["severity"],
                "severity_label": SEVERITY[ferry_risk["severity"]],
                "text": f"{ferry_risk['sea_state']} sea on {ferry_risk['crossing']} "
                f"(waves {ferry_risk['wave_m']} m) — {ferry_risk['label'].lower()}",
                "condition": f"{ferry_risk['sea_state']} sea",
                "where": ferry_risk["crossing"],
                "km_ahead": None,
                "clock": None,
                "system": None,
                "observed": False,
                "evidence": "prediction",
            },
        )
    risk = None
    if extra >= 1 or ferry_risk:
        level = max(
            ferry_risk["severity"] if ferry_risk else 0,
            2 if extra >= 20 else 1 if extra >= 1 else 0,
        )
        risk = {
            "level": SEVERITY[level],
            "severity": level,
            "road_minutes": round(extra),
            "ferry": ferry_risk["label"] if ferry_risk else None,
            "text": " · ".join(
                x
                for x in (
                    f"~{round(extra)} min slower on the road" if extra >= 1 else None,
                    f"sailing: {ferry_risk['label'].lower()}" if ferry_risk else None,
                )
                if x
            ),
            "evidence": "prediction",
            "provenance": "proposed",
        }
    alerts.sort(key=lambda a: (-a["severity"], a["km_ahead"] if a["km_ahead"] is not None else -1))
    return {"alerts": alerts, "risk": risk, "worst": worst, "segments": segments}


def weather_view(tw: StationOpsTwin, hours: int = 12) -> dict:
    """Everything the Weather panel and the map overlay need."""
    from app.simulation.station_ops.tracking import PLACES

    hours = max(3, min(24, int(hours)))
    now = tw.now_minute
    steps = [
        {"offset_h": h, "clock": clock(now + 60 * h), "systems": system_rows(tw, now + 60 * h)}
        for h in range(0, hours + 1, 3)
    ]
    places = [place_forecast(tw, code, hours) for code in PLACES]
    xs = crossings(tw, hours)
    warnings = []
    for p in places:
        w = p["worst"]
        if w["severity"] >= 2:
            warnings.append(
                {
                    "where": p["code"],
                    "severity": w["severity"],
                    "severity_label": w["severity_label"],
                    "text": f"{w['condition']} at {p['code']} — gusts {w['gust_kph']} km/h",
                }
            )
    for x in xs:
        w = x["worst"]
        if w["risk_severity"] >= 2:
            warnings.append(
                {
                    "where": x["crossing"],
                    "severity": w["risk_severity"],
                    "severity_label": SEVERITY[w["risk_severity"]],
                    "text": f"{w['sea_state']} sea on {x['crossing']} at {w['clock']} "
                    f"(waves {w['wave_m']} m) — {w['sailing_risk'].lower()}",
                }
            )
    warnings.sort(key=lambda w: -w["severity"])
    station = next(p for p in places if p["code"] == "STATION")
    return {
        "now": clock(now),
        "station": station,
        "places": places,
        "crossings": xs,
        "steps": steps,
        "warnings": warnings,
        "thresholds": {
            "wave_possible_delay_m": WAVE_POSSIBLE_DELAY_M,
            "wave_disruption_m": WAVE_DISRUPTION_M,
            "wind_road_slow_kph": WIND_ROAD_SLOW_KPH,
            "gust_high_sided_kph": GUST_HIGH_SIDED_KPH,
            "provenance": "proposed",
        },
        "note": SOURCE_NOTE,
    }
