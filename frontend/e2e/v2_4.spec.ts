// v2.4 end to end against the running stack: the PM shift & yard, missing
// parcels (the bag search is a floor instruction — the record only changes
// once it is done on the floor), the next-shift pack and the PDFs.
// Simulated only.
import type { APIRequestContext } from "@playwright/test";
import { expect, test } from "./fixtures.ts";

const API = process.env.E2E_API_URL ?? "http://localhost:8010";
const SID = `${API}/runtime/sessions/default`;

async function day(request: APIRequestContext, minute: number, mode = "advise", seed = 3) {
  const r = await request.post(`${API}/runtime/sessions`, { data: { preset: "normal_day", seed, mode, speed: 1 } });
  expect(r.ok()).toBeTruthy();
  await seek(request, minute);
}
async function seek(request: APIRequestContext, minute: number) {
  const s = await request.post(`${SID}/seek`, { data: { minute } });
  expect(s.ok()).toBeTruthy();
  await request.post(`${SID}/control`, { data: { paused: true } });
}
async function isPdf(request: APIRequestContext, url: string) {
  const r = await request.get(url);
  expect(r.status()).toBe(200);
  expect(r.headers()["content-type"]).toContain("application/pdf");
  expect((await r.body()).subarray(0, 5).toString()).toBe("%PDF-");
}

type Item = { id: string; status: string; search_task?: string | null; aisle?: string; recommended_bags?: string[]; locator?: { bags_to_80: number; bags_in_aisle: number } };
async function missing(request: APIRequestContext): Promise<{ items: Item[]; summary: { missing_open: number } }> {
  return (await request.get(`${SID}/missing-parcels`)).json();
}

test.afterEach(async ({ request }) => {
  await request.post(`${SID}/control`, { data: { paused: false } });
});

test("PM shift & yard: leaders, the PM associate, chores and a truck's two-phase GTDR", async ({ page, request }) => {
  await day(request, 1000);
  const d = await (await request.get(`${SID}/pm-shift`)).json();
  await page.goto("/pm-shift");
  await expect(page.getByRole("heading", { level: 1, name: "PM shift & yard" })).toBeVisible();
  await expect(page.getByTestId("pm-leaders").locator("tbody tr")).toHaveCount(d.leaders.length);
  // the PM associate has its own rota row; the PM leaders' row has no associate
  const rota = d.leaders as { shift: string; associates: number }[];
  expect(rota.find((l) => l.shift === "PM associate")?.associates).toBe(1);
  expect(rota.find((l) => l.shift === "PM (close-out)")?.associates).toBe(0);
  await expect(page.getByTestId("pm-leaders")).toContainText("PM associate");
  await expect(page.getByTestId("pm-leaders")).toContainText("PM (close-out)");
  await expect(page.getByRole("heading", { name: `PM associate — ${d.associate.login}` })).toBeVisible();
  await expect(page.getByTestId("pm-task")).not.toBeEmpty();
  await expect(page.getByTestId("pm-chores").getByRole("meter")).toHaveCount(d.chores.length);
  await expect(page.getByTestId("pm-gauges").getByRole("meter")).toHaveCount(2);
  await expect(page.getByTestId("pm-gtdr-rule")).toContainText("Arriving: outside phase, then inside phase");

  // a truck with GTDR records: expand it and see both phases as checklists
  const truck = d.trucks.find((t: { gtdr_records: unknown[] }) => t.gtdr_records.length > 0);
  expect(truck, "a truck with a GTDR by 16:40").toBeTruthy();
  const btn = page.getByTestId(`pm-expand-${truck.id}`);
  await expect(btn).toHaveAttribute("aria-expanded", "false");
  await btn.click();
  await expect(btn).toHaveAttribute("aria-expanded", "true");
  const g = truck.gtdr_records[0];
  const card = page.getByTestId(`gtdr-${g.gtdr_id}`);
  await expect(card).toBeVisible();
  for (const ph of g.phases) await expect(card).toContainText(ph.label);
  await expect(card.getByRole("list").first().locator("li")).toHaveCount(g.phases[0].items.length);
  if (g.phases[0].status === "done") await expect(card).toContainText(`done ${g.phases[0].done_clock}`);

  // on shift: no handover yet, the open work is listed instead
  expect(d.ended).toBe(false);
  expect(d.handover).toEqual([]);
  if (d.outstanding.length) for (const h of d.outstanding) await expect(page.getByTestId("pm-outstanding")).toContainText(h);
  else await expect(page.getByTestId("pm-outstanding-empty")).toBeVisible();
  await expect(page.getByTestId("pm-handover")).toHaveCount(0);

  // off shift: the handover is written
  await seek(request, 1300);
  const e = await (await request.get(`${SID}/pm-shift`)).json();
  expect(e.ended).toBe(true);
  await page.reload();
  if (e.handover.length) for (const h of e.handover) await expect(page.getByTestId("pm-handover")).toContainText(h);
  await expect(page.getByTestId("pm-outstanding")).toHaveCount(0);
});

test("missing parcels: the locator, and a bag search issues a floor instruction that changes the record only when done", async ({ page, request }) => {
  await day(request, 400);
  const before = await missing(request);
  const open = before.items.filter((i) => ["missing", "searching", "not_found"].includes(i.status));
  expect(open.length).toBeGreaterThan(0);

  await page.goto("/missing-parcels");
  await expect(page.getByRole("heading", { level: 1, name: "Missing parcels" })).toBeVisible();
  await expect(page.getByTestId("mp-how").locator("li")).toHaveCount((before as unknown as { how: string[] }).how.length);
  await expect(page.getByTestId("mp-backlog-count")).toHaveText(
    String((before as unknown as { over_threshold_backlog?: number }).over_threshold_backlog ?? 0),
  );
  await expect(page.getByTestId("mp-open-count")).toHaveText(String(before.summary.missing_open));
  await expect(page.getByTestId("mp-by-aisle")).toBeVisible();

  const it = open[open.length - 1]; // the oldest open item
  const rec = it.recommended_bags!;
  await expect(page.getByTestId(`mp-cover-${it.id}`)).toContainText(`vs ${it.locator!.bags_in_aisle} bags in the aisle`);
  const searchBtn = page.getByTestId(`mp-search-${it.id}`);
  await expect(searchBtn).toContainText(`Search these bags (${rec.length})`);
  // the checkboxes adjust the selection
  const first = page.getByTestId(`mp-bag-${it.id}-${rec[0]}`);
  await expect(first).toBeChecked();
  await first.uncheck();
  await expect(searchBtn).toContainText(`Search these bags (${rec.length - 1})`);
  await first.check();
  await expect(searchBtn).toContainText(`Search these bags (${rec.length})`);

  await searchBtn.click();
  const pending = page.getByTestId(`mp-pending-${it.id}`);
  await expect(pending).toContainText(/Floor instruction FL-\d+ issued/);
  await expect(pending).toContainText("Nothing changes here until it is marked done on the floor");

  // the record has not changed yet — only an instruction exists
  const task = ((await (await request.get(`${SID}/state`)).json()).views.floor_tasks.items as {
    id: string;
    kind: string;
    status: string;
    intervention: { target: string; params: { bags: string[] } };
  }[]).find((t) => t.kind === "search_bags" && t.intervention.target === it.id && t.status === "to_do");
  expect(task, "a search_bags floor task").toBeTruthy();
  expect(task!.intervention.params.bags).toEqual(rec);
  const waiting = (await missing(request)).items.find((x) => x.id === it.id)!;
  expect(waiting.status).toBe("searching");
  expect(waiting.search_task).toBe(task!.id);
  await expect(page.getByTestId(`mp-item-${it.id}`)).toContainText("Search on the floor");
  // a second search while one waits on the floor is refused
  expect((await request.post(`${SID}/missing-parcels/${it.id}/search`, { data: { bags: [] } })).status()).toBe(409);

  // done on the floor → the search is recorded on the item
  await pending.getByTestId(`floor-done-${task!.id}`).click();
  await expect
    .poll(async () => (await missing(request)).items.find((x) => x.id === it.id)!.status)
    .not.toMatch(/^(missing|searching)$/);
  const after = (await (await request.get(`${SID}/missing-parcels`)).json()).items.find((x: { id: string }) => x.id === it.id);
  expect(after.searches.length).toBe(1);
  if (after.status === "found") {
    await expect(page.getByTestId("mp-resolved")).toContainText(it.id);
    await expect(page.getByTestId("mp-resolved")).toContainText("Found");
  } else {
    await expect(page.getByTestId(`mp-item-${it.id}`)).toContainText("Already searched");
  }
});

test("missing-parcel search API: 404 unknown, 422 bad or out-of-aisle bag, 409 already resolved", async ({ request }) => {
  await day(request, 400);
  expect((await request.post(`${SID}/missing-parcels/MP-9999/search`, { data: { bags: [] } })).status()).toBe(404);
  expect((await request.post(`${SID}/missing-parcels/MP-0001/search`, { data: { bags: ["bad bag"] } })).status()).toBe(422);
  const items = (await missing(request)).items;
  const a = items.find((i) => i.status === "missing");
  const other = items.find((i) => i.aisle !== a?.aisle && i.recommended_bags?.length);
  expect(a && other, "two open items in different aisles").toBeTruthy();
  const r = await request.post(`${SID}/missing-parcels/${a!.id}/search`, { data: { bags: [other!.recommended_bags![0]] } });
  expect(r.status()).toBe(422);
  await seek(request, 1300);
  const closed = (await missing(request)).items.find((i) => !["missing", "searching", "not_found"].includes(i.status));
  expect(closed, "a resolved item by the end of the day").toBeTruthy();
  expect((await request.post(`${SID}/missing-parcels/${closed!.id}/search`, { data: { bags: [] } })).status()).toBe(409);
});

test("stow page links to missing parcels with the open count", async ({ page, request }) => {
  await day(request, 400);
  const m = await missing(request);
  await page.goto("/stow");
  await expect(page.getByTestId("stow-missing-count")).toHaveText(String(m.summary.missing_open));
  await page.getByTestId("stow-missing-link").click();
  await expect(page).toHaveURL(/\/missing-parcels$/);
});

test.describe("next shift", () => {
  test.setTimeout(180_000);

  test("not ready before the final truckfile; then the pack, approve and the PDF", async ({ page, request }) => {
    await day(request, 400);
    await page.goto("/next-shift");
    await expect(page.getByRole("heading", { level: 1, name: "Next shift" })).toBeVisible();
    await expect(page.getByTestId("ns-not-ready")).toContainText("Not ready yet");
    await expect(page.getByTestId("ns-pdf-disabled")).toBeVisible();
    await expect(page.getByTestId("ns-plan-link")).toHaveAttribute("href", "/closeout?tab=plan");
    expect((await request.get(`${SID}/next-shift.pdf`)).status()).toBe(409);

    await seek(request, 1300);
    const d = await (await request.get(`${SID}/next-shift`)).json();
    expect(d.ready).toBe(true);
    await page.reload();
    await expect(page.getByTestId("ns-pdf")).toHaveAttribute("href", /next-shift\.pdf$/);
    await expect(page.getByTestId("ns-risks").locator("tbody tr")).toHaveCount(d.risks.length);
    await expect(page.getByTestId("ns-volume")).toContainText(d.volume.ofd_volume.toLocaleString("en-US"));
    await expect(page.getByTestId("ns-volume")).toContainText(d.volume.still_to_come.toLocaleString("en-US"));
    expect(d.risks.filter((x: { risk: string }) => x.risk === "PM handover").length).toBeLessThanOrEqual(1);
    await expect(page.getByTestId("ns-trucks-to-come").locator("tbody tr")).toHaveCount(Math.max(1, d.trucks_to_come.length));
    await expect(page.getByTestId("ns-options").locator("tbody tr")).toHaveCount(3);
    await expect(page.getByTestId("ns-tph")).toBeVisible();
    await expect(page.getByTestId("ns-pick-advice")).toContainText(/VET needed for \d+|VTO could be offered to \d+|Exactly staffed/);
    await expect(page.getByTestId("ns-waves").locator("tbody tr")).toHaveCount(d.calculators.progress.length);
    await isPdf(request, `${SID}/next-shift.pdf`);

    await expect(page.getByTestId("ns-plan-status")).toContainText("draft");
    await page.getByTestId("ns-approve").click();
    await expect(page.getByTestId("ns-plan-status")).toContainText("approved");
    await expect(page.getByTestId("ns-approve")).toHaveCount(0);
  });
});

test("shift report: Download PDF, missing-parcels summary and the PM handover", async ({ page, request }) => {
  await day(request, 1000);
  expect((await (await request.get(`${SID}/report`)).json()).pm_shift.handover).toEqual([]);
  await page.goto("/report");
  await expect(page.getByTestId("report-handover-empty")).toContainText("when the PM associate goes off shift");
  await seek(request, 1300);
  const r = await (await request.get(`${SID}/report`)).json();
  await page.goto("/report");
  await expect(page.getByTestId("report-pdf")).toHaveAttribute("href", /\/report\.pdf$/);
  await expect(page.getByTestId("report-missing")).toContainText(String(r.missing_parcels.flagged));
  for (const h of r.pm_shift.handover) await expect(page.getByTestId("report-handover")).toContainText(h);
  await isPdf(request, `${SID}/report.pdf`);
});
