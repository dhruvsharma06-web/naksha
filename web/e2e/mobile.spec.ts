import { expect, test } from "@playwright/test";

test("design page fits a phone screen with no sideways scroll", async ({ page }) => {
  await page.goto("/projects/sample-2bhk/designs/1");
  await expect(page.getByRole("img", { name: "Floor 0 plan" })).toBeVisible();
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  expect(overflow).toBeLessThanOrEqual(1);
});

test("new project form fits a phone screen", async ({ page }) => {
  await page.goto("/projects/new");
  await expect(page.getByRole("button", { name: "Generate design" })).toBeVisible();
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  expect(overflow).toBeLessThanOrEqual(1);
});

test("studio page fits a phone screen", async ({ page }) => {
  await page.goto("/projects/sample-2bhk/studio");
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Design Studio");
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  expect(overflow).toBeLessThanOrEqual(1);
});

test("deviations page with the site photo panel fits a phone screen", async ({ page }) => {
  await page.goto("/projects/sample-villa/deviations");
  await expect(page.getByTestId("site-photo")).toBeVisible();
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  expect(overflow).toBeLessThanOrEqual(1);
});

test("quotes page with the counter-offer fits a phone screen", async ({ page }) => {
  await page.goto("/projects/sample-2bhk/quotes");
  await expect(page.getByTestId("counter-offer")).toBeVisible();
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  expect(overflow).toBeLessThanOrEqual(1);
});

test("design page with element issues and Vastu score fits a phone screen", async ({ page }) => {
  await page.goto("/projects/sample-2bhk/designs/1");
  await page.locator("[data-element-id=f0_d_toilet] [data-hit]").click();
  await expect(page.getByTestId("element-deviations")).toBeVisible();
  await expect(page.getByTestId("vastu-score")).toBeVisible();
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  expect(overflow).toBeLessThanOrEqual(1);
});

test("3D walk mode fits a phone screen", async ({ page }) => {
  await page.goto("/projects/sample-2bhk/designs/1");
  await page.getByRole("tab", { name: "3D" }).click();
  await page.getByRole("button", { name: "Walk inside" }).click();
  await expect(page.getByRole("button", { name: "Move forward" })).toBeVisible();
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  expect(overflow).toBeLessThanOrEqual(1);
});

test("quotes page with a typed budget fits a phone screen", async ({ page }) => {
  await page.goto("/projects/sample-2bhk/quotes");
  await page.getByTestId("budget-input-structure").fill("2,50,000");
  await expect(page.getByTestId("stage-status-structure")).toContainText("over");
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  expect(overflow).toBeLessThanOrEqual(1);
});

test("rent and resale page fits a phone screen", async ({ page }) => {
  await page.goto("/projects/sample-villa/value");
  await expect(page.getByTestId("estimate-rent-range")).toBeVisible();
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  expect(overflow).toBeLessThanOrEqual(1);
});

test("renovation page fits a phone screen", async ({ page }) => {
  await page.goto("/projects/sample-2bhk/renovation");
  await expect(page.getByTestId("renovation-total")).toBeVisible();
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  expect(overflow).toBeLessThanOrEqual(1);
});
