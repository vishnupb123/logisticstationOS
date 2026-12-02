// v2.1 end to end against the running stack: trip tracking (Linehauls → View
// → synthetic map page), Settings tabs, Dispatch swipe-to-finish columns and
// the "Left — no swipe" reminder, the Sort flow-balance card + belt cards,
// the sequencing banner, and the new package-list columns. Simulated only.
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

test.afterEach(async ({ request }) => {
  await request.post(`${SID}/control`, { data: { paused: false } });
});

test("trip tracking: View opens the trip page with map, legs, stops and watch toggle", async ({ page, request }) => {
  await day(request, "pitch_day", 3, "observe", 150);
  const { trips } = (await (await request.get(`${SID}/trips`)).json()) as {
    trips: { trip_id: string; via_ferry: boolean; status: string }[];
  };
  const ferry = trips.find((t) => t.via_ferry && !["Arrived", "In Yard", "Unloading", "Cancelled"].includes(t.status));
  expect(ferry, "a ferry trip on its way").toBeTruthy();
  const detail = await (await request.get(`${SID}/trips/${ferry!.trip_id}`)).json();

  await page.goto("/inbound");
  await page.getByRole("tab", { name: "Linehauls" }).click();
  await expect(page.getByTestId("trips-map")).toBeVisible();
  await expect(page.getByTestId("trips-map-list")).toContainText(ferry!.trip_id);
  // the same map shows tomorrow's truckfile
  await page.getByTestId("trips-day-tomorrow").click();
  await expect(page.getByTestId("trips-map-list").locator("li").first()).toBeVisible();
  await page.getByTestId("trips-day-today").click();
  await page.getByTestId(`view-trip-${ferry!.trip_id}`).click();
  await expect(page).toHaveURL(new RegExp(`/inbound/trips/${ferry!.trip_id}$`));
  await expect(page.getByRole("heading", { level: 1, name: `Trip ${ferry!.trip_id}` })).toBeVisible();

  const map = page.getByTestId("trip-map");
  await expect(map).toBeVisible();
  // real basemap (Leaflet) carrying the trip's legs and its current position
  await expect(map.locator(".leaflet-tile-pane")).toHaveCount(1);
  await expect(map.locator("path.tmap-leg--ferry")).toHaveCount(detail.legs.filter((l: { mode: string }) => l.mode === "ferry").length);
  await expect(map.locator(".tmap-truck")).toHaveCount(1);
  // the map has a real, bounded height
  const box = await map.boundingBox();
  expect(box!.height).toBeGreaterThan(150);
  expect(box!.height).toBeLessThanOrEqual(441);

  await expect(page.getByTestId("trip-eta")).toHaveText(detail.eta);
  await expect(page.getByTestId("trip-stops").locator("li")).toHaveCount(detail.stops.length);
  await expect(page.getByTestId("trip-legs-table")).toContainText("Ferry");
  await expect(page.getByTestId("trip-timeline")).toContainText(detail.timeline[0].event);
  await expect(page.getByTestId("trip-note")).toContainText(/fictional/i);

  await page.getByTestId("trip-watch").click();
  await expect(page.getByTestId("trip-header").getByRole("status")).toContainText(/watch/i);
  await expect
    .poll(async () => (await (await request.get(`${SID}/trips/${ferry!.trip_id}`)).json()).watched)
    .toBe(true);
  await page.getByTestId("trip-back").click();
  await expect(page.getByTestId("linehaul-incoming")).toBeVisible();
});

test("settings: OPS Clock, Breaks, WIP Settings and Indirect HC tabs", async ({ page, request }) => {
  await day(request, "normal_day", 3, "observe", 420);
  await page.goto("/settings");
  await expect(page.getByRole("tab", { name: "OPS Clock" })).toHaveAttribute("aria-selected", "true");
  await expect(page.getByTestId("ops-clock")).toContainText("Induct end");
  await expect(page.getByTestId("ops-clock")).toContainText("09:30");
  await expect(page.getByTestId("site-profile")).toContainText("sequencing minutes");
  await page.getByRole("tab", { name: "Breaks" }).click();
  await expect(page.getByTestId("breaks-table")).toContainText("Unpaid");
  await expect(page.getByTestId("breaks-table")).toContainText("Paid");
  await page.getByRole("tab", { name: "WIP Settings" }).click();
  await expect(page.getByTestId("wip-settings")).toContainText("Stow WIP Upper (minutes)");
  await expect(page.getByTestId("setting-stow_wip_upper_min")).toBeVisible();
  await page.getByRole("tab", { name: "Indirect HC" }).click();
  await expect(page.getByTestId("indirect-hc")).toContainText("Pusher");
});

test("dispatch: STF columns, Left — no swipe badge and a targeted reminder", async ({ page, request }) => {
  // observe mode so no agent reminds the drivers before the test does
  await day(request, "normal_day", 80825, "observe", 760);
  const st = await (await request.get(`${SID}/state`)).json();
  const unswiped = st.views.dispatch.drivers.filter((d: { state: string }) => d.state === "left_no_swipe");
  expect(unswiped.length, "vans left without swipe at 12:40").toBeGreaterThan(0);

  await page.goto("/dispatch");
  const table = page.getByTestId("driver-table");
  for (const h of ["Wave window", "Carts", "Left yard", "STF"]) await expect(table.locator("th", { hasText: h }).first()).toBeVisible();
  await expect(page.getByTestId("no-swipe-alert")).toContainText(unswiped[0].route_id);
  await page.getByRole("button", { name: /^No swipe/ }).click();
  await expect(table.locator("tbody tr").filter({ hasText: unswiped[0].route_id })).toHaveCount(1);
  await expect(table.getByTestId("no-swipe-badge").first()).toContainText("Left — no swipe");
  await expect(table).toContainText(`${unswiped[0].carts_scanned}/${unswiped[0].carts}`);
  await expect(page.getByTestId("dsp-table")).toContainText("Left, no swipe");

  await page.getByTestId(`remind-swipe-${unswiped[0].route_id}`).click();
  await expect(table.getByRole("status").first()).not.toContainText(/error/i);
  await expect
    .poll(async () => {
      const s = await (await request.get(`${SID}/state`)).json();
      return s.views.dispatch.drivers.find((d: { route_id: string }) => d.route_id === unswiped[0].route_id).swipe_reminded;
    })
    .toBe(true);
});

async function markFloorDone(request: APIRequestContext, kind: string) {
  const st = await (await request.get(`${SID}/state`)).json();
  const t = st.views.floor_tasks.items.find((x: { kind: string; status: string }) => x.kind === kind && x.status === "to_do");
  expect(t, `a ${kind} floor task to do`).toBeTruthy();
  const r = await request.post(`${SID}/floor-tasks/${t.id}/done`);
  expect(r.ok()).toBeTruthy();
}

test("sort: flow-balance card levers, pause-belt confirm, belt cards and fast start", async ({ page, request }) => {
  await day(request, "normal_day", 3, "observe", 420);
  const st = await (await request.get(`${SID}/state`)).json();
  await page.goto("/induct");
  const flow = page.getByTestId("flow-balance");
  await expect(flow).toBeVisible();
  await expect(flow).toContainText("Stow FPH");
  await expect(flow.getByTestId("flow-wip-state")).toContainText(/band/);
  await expect(page.getByTestId("kpi-fast-start")).toContainText(`/${st.views.induct_v2.fast_start.lines}`);
  await expect(page.getByTestId("kpi-induct-fph")).toBeVisible();

  const cards = page.getByTestId("belt-cards");
  const active = st.views.induct_v2.areas.filter((a: { status: string }) => a.status !== "Unstaffed");
  await expect(cards.locator(".belt-card")).toHaveCount(active.length);
  await expect(cards).toContainText("NC1");
  await expect(cards).toContainText("of benchmark");

  // v2.3: a loader-mix change is a floor action — the button only issues an
  // instruction; the mix changes once it is marked done on the floor
  await flow.getByTestId("flow-mix-smalls").click();
  await expect(flow.getByRole("status").first()).toContainText(/smalls/);
  await expect(flow.getByRole("status").first()).toContainText(/floor instruction/);
  await markFloorDone(request, "induct_mix");
  await expect(flow.getByTestId("flow-mix-regular")).toBeVisible();

  await flow.getByTestId("flow-pause-open").click();
  const dlg = page.getByTestId("pause-belt-dialog");
  await expect(dlg).toBeVisible();
  await expect(dlg).toContainText("last resort");
  await expect(dlg).toContainText(/downstream/);
  await page.keyboard.press("Escape");
  await expect(dlg).toHaveCount(0);
  await flow.getByTestId("flow-pause-open").click();
  await dlg.getByTestId("pause-belt-minutes").selectOption("10");
  await dlg.getByTestId("pause-belt-confirm").click();
  await expect(dlg.getByTestId("pause-belt-effect")).toContainText(/floor instruction/);
  await markFloorDone(request, "pause_belt");
  await expect
    .poll(async () => (await (await request.get(`${SID}/state`)).json()).views.induct_v2.flow.actions.some((a: { action: string }) => a.action === "pause_belt"))
    .toBe(true);
});

test("cycle banner: sequencing is an info banner with only force induct", async ({ page, request }) => {
  await day(request, "normal_day", 3, "observe", 580);
  await page.goto("/command");
  const banner = page.getByTestId("cycle-banner");
  await expect(banner).toHaveAttribute("data-phase", "sequencing");
  await expect(banner).toContainText(/sequencing in progress/i);
  await expect(banner.getByTestId("sequencing-info")).toContainText("Pick starts");
  await expect(banner.getByTestId("cycle-force-induct")).toBeVisible();
  await expect(banner.getByTestId("cycle-change")).toHaveCount(0);
  await expect(banner.getByTestId("cycle-enable")).toHaveCount(0);
});

test("packages: the list drawer shows size, cluster, sort zone and minutes in status", async ({ page, request }) => {
  await day(request, "normal_day", 3, "observe", 700);
  await page.goto("/packages");
  const tree = page.getByTestId("dwell-cycle");
  await tree.getByRole("button", { name: "Pending Depart", exact: true }).click();
  await tree.locator(".status-tree__row .count-link").first().click();
  const list = page.getByTestId("package-list");
  for (const h of ["Size", "Sort zone", "Min in status", "Cluster"]) await expect(list.locator("th", { hasText: h }).first()).toBeVisible();
  await expect(list.locator("tbody tr").first()).toContainText(/[AB]\d+-\d[A-Z]/);
});
