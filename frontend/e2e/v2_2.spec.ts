// v2.2 end to end against the running stack: linehaul trip cards, the
// Weather updates & forecast card, the map's weather overlay (toggle + 3 h
// steps) and the restructured trip page (alerts, stop cards, details table,
// weather along route). pitch_day seed 3 at 02:30 has a gale over both ferry
// crossings. Simulated only.
import type { APIRequestContext } from "@playwright/test";
import { expect, test } from "./fixtures.ts";

const API = process.env.E2E_API_URL ?? "http://localhost:8010";
const SID = `${API}/runtime/sessions/default`;

async function day(request: APIRequestContext, preset: string, seed: number, mode: string, minute: number, paused = true) {
  const r = await request.post(`${API}/runtime/sessions`, { data: { preset, seed, mode, speed: 1 } });
  expect(r.ok()).toBeTruthy();
  const s = await request.post(`${SID}/seek`, { data: { minute } });
  expect(s.ok()).toBeTruthy();
  if (paused) await request.post(`${SID}/control`, { data: { paused: true } });
}

type Sys = { id: string };
type Weather = {
  station: { now: { condition: string } };
  crossings: { crossing: string; now: { sailing_risk: string } }[];
  steps: { offset_h: number; clock: string; systems: Sys[] }[];
  warnings: { text: string }[];
};

test.afterEach(async ({ request }) => {
  await request.post(`${SID}/control`, { data: { paused: false } });
});

test("linehauls: trip cards, weather card and the map's weather overlay", async ({ page, request }) => {
  await day(request, "pitch_day", 3, "observe", 150);
  const { trips } = (await (await request.get(`${SID}/trips`)).json()) as {
    trips: { trip_id: string; alerts: { text: string }[] }[];
  };
  const wx = (await (await request.get(`${SID}/weather?hours=12`)).json()) as Weather;
  expect(wx.crossings.length).toBe(2);
  expect(wx.steps[0].systems.length, "a weather system is on the map at 02:30").toBeGreaterThan(0);
  const alerted = trips.find((t) => t.alerts.length > 0);
  expect(alerted, "a trip with weather / delay alerts").toBeTruthy();

  await page.goto("/inbound?tab=linehauls");
  const list = page.getByTestId("trips-map-list");
  await expect(list.locator(":scope > li")).toHaveCount(trips.length);
  const card = list.locator(":scope > li").filter({ hasText: alerted!.trip_id });
  await expect(card.getByRole("note").first()).toBeVisible();
  await expect(card).toContainText("Needed by:");
  await expect(card).toContainText(/\d+ km • /);

  // weather card: station now + hourly, both crossings, warnings, the synthetic note
  const panel = page.getByTestId("weather-panel");
  await expect(panel.getByTestId("weather-station")).toContainText(wx.station.now.condition);
  await expect(panel.getByTestId("weather-crossing")).toHaveCount(2);
  for (const c of wx.crossings) await expect(panel.getByTestId("weather-crossings")).toContainText(c.crossing);
  await expect(panel.getByTestId("weather-crossings")).toContainText(wx.crossings[0].now.sailing_risk);
  await expect(panel.getByTestId("weather-crossings")).toContainText("Next sailings");
  if (wx.warnings.length) await expect(panel.getByTestId("weather-warnings").locator("li")).toHaveCount(wx.warnings.length);
  await expect(panel.getByTestId("weather-note")).toContainText("Synthetic weather model — not a live forecast");

  // map overlay: one circle per system, toggle hides/shows, steps switch
  const map = page.getByTestId("trips-map");
  await expect(map.locator("path.tmap-wx")).toHaveCount(wx.steps[0].systems.length);
  await expect(map.locator("path.tmap-route").first()).toBeAttached();
  await page.getByTestId("wx-toggle").uncheck();
  await expect(map.locator("path.tmap-wx")).toHaveCount(0);
  await page.getByTestId("wx-toggle").check();
  await expect(map.locator("path.tmap-wx")).toHaveCount(wx.steps[0].systems.length);
  const later = wx.steps.find((s) => s.offset_h === 9)!;
  await page.getByTestId("wx-step-9").click();
  await expect(page.getByTestId("wx-step-9")).toHaveAttribute("aria-pressed", "true");
  await expect(page.getByTestId("wx-step-label")).toContainText(`Forecast ${later.clock}`);
  await expect(map.locator("path.tmap-wx")).toHaveCount(later.systems.length);
  await page.getByTestId("wx-step-0").click();
  await expect(page.getByTestId("wx-step-label")).toContainText("Weather now");
});

test("trip page: alerts, stop cards, details table and weather along the route", async ({ page, request }) => {
  await day(request, "pitch_day", 3, "observe", 150);
  const { trips } = (await (await request.get(`${SID}/trips`)).json()) as {
    trips: { trip_id: string; via_ferry: boolean; status: string; alerts: unknown[] }[];
  };
  const ferry = trips.find(
    (t) => t.via_ferry && t.alerts.length && !["Arrived", "In Yard", "Unloading", "Cancelled"].includes(t.status),
  );
  expect(ferry, "a ferry trip on its way with alerts").toBeTruthy();
  const detail = await (await request.get(`${SID}/trips/${ferry!.trip_id}`)).json();
  const wx = (await (await request.get(`${SID}/weather?hours=12`)).json()) as Weather;

  await page.goto(`/inbound/trips/${ferry!.trip_id}`);
  await expect(page.getByTestId("trip-alerts").getByRole("note").first()).toBeVisible();
  await expect(page.getByTestId("trip-header")).toContainText(detail.eta);

  const map = page.getByTestId("trip-map");
  await expect(map.locator("path.tmap-leg").first()).toBeAttached();
  await expect(map.locator("path.tmap-wx")).toHaveCount(wx.steps[0].systems.length);

  const stops = page.getByTestId("trip-stops").locator(":scope > li");
  await expect(stops).toHaveCount(detail.stops.length);
  await expect(stops.first()).toContainText("Arrival");
  await expect(stops.first()).toContainText("Departure");
  await expect(stops.first()).toContainText("Sch.");
  await expect(stops.first()).toContainText(/#: [\d,]+ · W: [\d,]+ kg · V: [\d.]+ m³/);
  await expect(stops.last()).toContainText(detail.stops.at(-1).code);
  await expect(page.getByText(/A = automatic \(geofence\)/)).toBeVisible();

  const details = page.getByTestId("trip-details");
  await expect(details).toContainText("Facility sequence");
  await expect(details).toContainText(detail.details.facility_sequence);
  await expect(details).toContainText("Contract type");
  await expect(details).toContainText(`${detail.details.manifest_requests} request`);

  const weather = page.getByTestId("trip-weather");
  await expect(weather).toBeVisible();
  await expect(weather).toContainText(/prediction/);
  if (detail.weather.alerts.length) await expect(weather.getByRole("note").first()).toBeVisible();
  await expect(page.getByTestId("trip-legs-table").locator("th", { hasText: "km" })).toBeVisible();
});
