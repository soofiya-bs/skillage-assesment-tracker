// The flows the institute depends on every day, clicked through in a real browser on demo data:
// signing in, a teacher giving a class activity and grading it, and a student seeing their scores.
import { expect, test, type Page } from "@playwright/test";

const FACULTY = { email: "ravi@skillage.in", password: "staff123" };
const STUDENT = { email: "diya.chopra@student.skillage.in", password: "student123" };
const ADMIN = { email: "admin@skillage.in", password: "admin123" };

async function signIn(page: Page, who: { email: string; password: string }) {
  await page.goto("/");
  await page.getByLabel("Email").fill(who.email);
  await page.getByLabel("Password", { exact: true }).fill(who.password);
  await page.getByRole("button", { name: "Sign in" }).click();
  // signed in: "Sign out" in the sidebar, or on a phone the menu button (Sign out is inside the menu)
  await expect(page.getByRole("button", { name: /^(Sign out|Open menu)$/ }).filter({ visible: true })).toBeVisible();
}

test("a wrong password is refused and says so", async ({ page }) => {
  await page.goto("/");
  await page.getByLabel("Email").fill(FACULTY.email);
  await page.getByLabel("Password", { exact: true }).fill("not-the-password");
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByText(/incorrect|invalid|wrong/i)).toBeVisible();
  await expect(page.getByRole("button", { name: "Sign out" })).toHaveCount(0);
});

test("a teacher gives a class activity and grades the whole batch", async ({ page }) => {
  await signIn(page, FACULTY);
  await page.getByRole("link", { name: "Tasks & Evaluation" }).click();
  await page.getByRole("button", { name: "New task / activity" }).click();

  const title = `Browser test activity ${Date.now()}`;
  await page.getByRole("button", { name: /Class activity/ }).click();
  await page.locator("input[name=title]").fill(title);
  const module = page.locator("#task-module");
  await module.selectOption({ index: 1 }); // the first module this teacher teaches in the batch
  await page.getByRole("button", { name: "Create" }).click();

  await expect(page).toHaveURL(/\/task\/\d+$/);
  await expect(page.getByRole("heading", { name: title })).toBeVisible();
  const counter = page.getByText(/^\d+\/\d+ evaluated$/);
  await expect(counter).toHaveText(/^0\/\d+ evaluated$/);

  await page.getByRole("button", { name: "Fill blanks with full marks" }).click();
  await page.getByRole("button", { name: "Save evaluations" }).click();
  await expect(page.getByText(/Saved \d+ evaluations/)).toBeVisible();
  await expect(counter).toHaveText(/^([1-9]\d*)\/\1 evaluated$/); // every student in the batch has a mark
});

test("a student sees their own scores and cannot open staff pages", async ({ page }) => {
  await signIn(page, STUDENT);
  await expect(page.getByText("Diya Chopra").first()).toBeVisible();
  const res = await page.request.get("/api/admin/users");
  expect(res.status()).toBe(403);
});

test("the admin can open people and batches", async ({ page }) => {
  await signIn(page, ADMIN);
  const users = await page.request.get("/api/admin/users");
  expect(users.ok()).toBeTruthy();
  const batches = await page.request.get("/api/admin/batches");
  expect(batches.ok()).toBeTruthy();
});

test("a session repeats on the chosen days until the end date", async ({ page }) => {
  await signIn(page, { email: "head@skillage.in", password: "head123" });
  await page.getByRole("link", { name: "Timetable & Meetings" }).click();
  await page.getByRole("button", { name: "Schedule class / meeting" }).click();

  const title = `Repeat check ${Date.now()}`;
  await page.locator("#ev-title").fill(title);
  await page.locator("#ev-date").fill("2099-06-03"); // a Wednesday
  await page.getByRole("button", { name: /Morning shift/ }).click();
  await page.getByLabel(/^Repeat/).check();
  const on = page.getByRole("group", { name: "Repeat on" });
  for (const d of ["Sat", "Sun"]) if ((await on.getByRole("button", { name: d }).getAttribute("aria-pressed")) === "true") await on.getByRole("button", { name: d }).click();
  for (const d of ["Mon", "Tue", "Wed", "Thu", "Fri"]) if ((await on.getByRole("button", { name: d }).getAttribute("aria-pressed")) !== "true") await on.getByRole("button", { name: d }).click();
  await page.getByRole("button", { name: "2 weeks" }).click(); // until Tue 16 June
  await expect(page.getByText(/^Books 10 sessions:/)).toBeVisible();
  await page.getByRole("button", { name: "Save" }).click();
  await expect(page.getByText("Scheduled 10 sessions")).toBeVisible();

  const events = await (await page.request.get("/api/events?from=2099-06-01&to=2099-06-20")).json();
  const mine = events.filter((e: any) => e.title === title).map((e: any) => e.start_at);
  expect(mine).toEqual(["03", "04", "05", "08", "09", "10", "11", "12", "15", "16"].map((d) => `2099-06-${d} 10:00:00`));
});

test("the eye button shows and hides the password", async ({ page }) => {
  await page.goto("/");
  const box = page.getByLabel("Password", { exact: true });
  await box.fill("secret123");
  await expect(box).toHaveAttribute("type", "password");
  await page.getByRole("button", { name: "Show password" }).click();
  await expect(box).toHaveAttribute("type", "text");
  await expect(box).toHaveValue("secret123");
  await page.getByRole("button", { name: "Hide password" }).click();
  await expect(box).toHaveAttribute("type", "password");
});

test.describe("on a phone", () => {
  test.use({ viewport: { width: 375, height: 812 } });

  test("the menu opens from a button and closes after picking a page", async ({ page }) => {
    await signIn(page, ADMIN);
    const menu = page.getByRole("button", { name: "Open menu" });
    await expect(menu).toBeVisible();
    await expect(page.getByRole("link", { name: "Reports" })).toBeHidden();
    await menu.click();
    await page.getByRole("link", { name: "Reports" }).click();
    await expect(page).toHaveURL(/#\/reports/);
    await expect(page.getByRole("link", { name: "Reports" })).toBeHidden();
    await expect(page.getByRole("button", { name: "Open menu" })).toBeVisible();
  });

  test("the top bar stays slim on a short page", async ({ page }) => {
    await signIn(page, STUDENT);
    await page.getByRole("button", { name: "Open menu" }).click();
    await page.getByRole("link", { name: "Grievances" }).click(); // a short page: the header used to stretch to fill it
    const bar = await page.locator("aside.side").boundingBox();
    expect(bar!.height).toBeLessThan(90);
    const menu = await page.getByRole("button", { name: "Open menu" }).boundingBox();
    expect(menu!.x + menu!.width).toBeLessThanOrEqual(375);
  });
});
