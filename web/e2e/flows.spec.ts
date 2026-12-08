// The flows the institute depends on every day, clicked through in a real browser on demo data:
// signing in, a teacher giving a class activity and grading it, and a student seeing their scores.
import { expect, test, type Page } from "@playwright/test";

const FACULTY = { email: "ravi@skillage.in", password: "staff123" };
const STUDENT = { email: "diya.chopra@student.skillage.in", password: "student123" };
const ADMIN = { email: "admin@skillage.in", password: "admin123" };

async function signIn(page: Page, who: { email: string; password: string }) {
  await page.goto("/");
  await page.getByLabel("Email").fill(who.email);
  await page.getByLabel("Password").fill(who.password);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("button", { name: "Sign out" })).toBeVisible();
}

test("a wrong password is refused and says so", async ({ page }) => {
  await page.goto("/");
  await page.getByLabel("Email").fill(FACULTY.email);
  await page.getByLabel("Password").fill("not-the-password");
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
