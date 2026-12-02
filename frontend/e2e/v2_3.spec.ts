// v2.3 end to end against the running stack: who does what (action classes),
// floor instructions (issue → done on the floor → effect check), the
// calculators, associate performance and tomorrow's plan. Simulated only.
import type { APIRequestContext } from "@playwright/test";
import { expect, test } from "./fixtures.ts";

const API = process.env.E2E_API_URL ?? "http://localhost:8010";
const SID = `${API}/runtime/sessions/default`;

async function day(request: APIRequestContext, minute: number, mode = "advise", seed = 3) {
  const r = await request.post(`${API}/runtime/sessions`, { data: { preset: "normal_day", seed, mode, speed: 1 } });
  expect(r.ok()).toBeTruthy();
  const s = await request.post(`${SID}/seek`, { data: { minute } });
  expect(s.ok()).toBeTruthy();
  await request.post(`${SID}/control`, { data: { paused: true } });
}

type FloorTask = { id: string; kind: string; status: string; work_item: string | null };
async function floorTasks(request: APIRequestContext): Promise<FloorTask[]> {
  return (await (await request.get(`${SID}/state`)).json()).views.floor_tasks.items;
}

test.afterEach(async ({ request }) => {
  await request.post(`${SID}/control`, { data: { paused: false } });
});

test("agent console: the who-does-what legend groups the action policy by class", async ({ page, request }) => {
  await day(request, 300);
  const policy = (await (await request.get(`${API}/runtime/action-policy`)).json()) as { class: string; label: string }[];
  await page.goto("/agent");
  const legend = page.getByTestId("who-does-what");
  await expect(legend).toBeVisible();
  for (const cls of ["auto", "system", "floor"]) {
    const items = policy.filter((p) => p.class === cls);
    await expect(page.getByTestId(`wdw-${cls}`).locator("li")).toHaveCount(items.length);
  }
  await expect(page.getByTestId("wdw-auto")).toContainText("Hourly truckfile refresh");
  await expect(page.getByTestId("wdw-floor")).toContainText("Stop a belt");
  await expect(page.getByTestId("floor-tasks")).toBeVisible();
  // pending recommendations show a class chip per intervention
  const pending = page.getByTestId("pending-recs");
  if (await pending.count()) await expect(pending.getByTestId("rec-interventions").first()).toBeVisible();
});

test("a floor button issues an instruction; done on the floor closes it and the check is scheduled", async ({ page, request }) => {
  await day(request, 300);
  await page.goto("/induct");
  const flow = page.getByTestId("flow-balance");
  const btn = flow.getByTestId("flow-mix-smalls");
  await expect(btn).toHaveAttribute("data-action-class", "floor");
  await expect(btn).toContainText("floor");
  await btn.click();
  const status = flow.getByRole("status").first();
  await expect(status).toContainText(/floor instruction FL-\d+ issued/);
  await expect(status).toContainText("mark done in Work Items once done on the floor");
  // the record has not changed yet: still the regular mix
  await expect(flow.getByTestId("flow-mix-smalls")).toBeVisible();

  const task = (await floorTasks(request)).find((t) => t.kind === "induct_mix" && t.status === "to_do");
  expect(task, "an induct_mix floor task to do").toBeTruthy();

  // work items: the floor_action row is labelled "Done on floor"
  await page.goto("/work-items");
  await expect(page.getByTestId(`wi-complete-${task!.work_item}`)).toHaveText("Done on floor");

  await page.goto("/agent");
  const row = page.getByTestId(`floor-task-${task!.id}`);
  await expect(row).toBeVisible();
  await row.getByTestId(`floor-done-${task!.id}`).click();
  await expect(page.getByTestId(`floor-verify-${task!.id}`)).toContainText(/Checking at \d\d:\d\d/);
  await expect.poll(async () => (await floorTasks(request)).find((t) => t.id === task!.id)?.status).toBe("done");

  // command center card lists to-do instructions and links to the full panel
  await page.goto("/command");
  await expect(page.getByTestId("floor-tasks-compact")).toBeVisible();
  await expect(page.getByTestId("cc-floor-all")).toHaveAttribute("href", "/agent#floor-instructions");
});

test.describe("calculators", () => {
  // the invalid one-off input is expected to fail with a 422 the page surfaces
  test.use({ allowedConsoleErrors: [/422/] });

  test("TPH tab computes a TPH; progress tab lists the waves; bad input shows the server's message", async ({ page, request }) => {
    await day(request, 400);
    await page.goto("/calculators");
    await expect(page.getByTestId("tph-value")).toHaveText(/^\d[\d,]*(\.\d)?$/);
    const before = await page.getByTestId("tph-value").textContent();
    await page.getByTestId("tph-volume").fill("20000");
    await expect(page.getByTestId("tph-value")).not.toHaveText(before!);
    await page.getByTestId("calc-reset").click();
    await expect(page.getByTestId("tph-value")).toHaveText(before!);
    await expect(page.getByTestId("calc-provenance")).toContainText(/observed|proposed/);

    await page.getByRole("tab", { name: "Pick & stage headcount" }).click();
    await expect(page.getByTestId("pick-advice")).toContainText(/VET needed for \d+|VTO could be offered to \d+|Exactly staffed/);

    await page.getByRole("tab", { name: "Pick & stage progress" }).click();
    const waves = page.getByTestId("progress-waves").locator("tbody tr");
    expect(await waves.count()).toBeGreaterThan(0);
    await expect(waves.first()).toContainText("Wave 1");
    await page.getByTestId("prog-hc").fill("-1");
    await expect(page.getByTestId("prog-error")).toContainText("422");
  });
});

test("associate performance: status counts, rows, governance note and previous shifts", async ({ page, request }) => {
  await day(request, 360);
  const d = await (await request.get(`${SID}/associates`)).json();
  await page.goto("/associates/performance");
  await expect(page.getByRole("heading", { level: 1, name: "Associate performance" })).toBeVisible();
  await expect(page.getByTestId("perf-governance")).toContainText(d.governance);
  await expect(page.getByTestId("count-on_floor")).toContainText(String(d.status_counts.on_floor));
  const rows = page.getByTestId("perf-table").locator("tbody tr");
  await expect(rows).toHaveCount(d.rows.length);
  await rows.first().click();
  await expect(page.getByTestId("perf-shifts")).toBeVisible();
  await expect(page.getByTestId("perf-shifts").locator("tbody tr").first()).toContainText(/yesterday|days ago/);
});

test("tomorrow's plan: drafted in the evening, then approve and download", async ({ page, request }) => {
  await day(request, 300);
  await page.goto("/closeout?tab=plan");
  await expect(page.getByTestId("plan-not-drafted")).toContainText("drafted in the evening");
  await expect(page.getByTestId("truckfile-refreshes")).toContainText("Time");

  await request.post(`${SID}/seek`, { data: { minute: 1120 } });
  await request.post(`${SID}/control`, { data: { paused: true } });
  await expect(page.getByTestId("plan-status")).toContainText("Draft", { timeout: 20_000 });
  await expect(page.getByTestId("plan-pdf")).toHaveAttribute("href", /shift-plan\.pdf$/);
  await expect(page.getByTestId("plan-options").locator("tbody tr")).toHaveCount(3);
  await expect(page.getByTestId("plan-options")).toContainText("Recommended");
  await page.getByTestId("plan-approve").click();
  await expect(page.getByTestId("plan-status")).toContainText("Approved");
  const pdf = await request.get(`${SID}/shift-plan.pdf`);
  expect(pdf.ok()).toBeTruthy();
});
