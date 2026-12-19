import { expect, test } from "@playwright/test";

test("rent and resale: ranges with the listings they rest on, marked as sample data", async ({ page }) => {
  await page.goto("/projects/sample-2bhk/value");
  await expect(page.getByTestId("sample-banner")).toBeVisible();
  await expect(page.getByRole("heading", { level: 1, name: "Rent & resale" })).toBeVisible();

  // Real output of agents/valuation on fixtures/listings_sample.json (made-up listings).
  await expect(page.getByTestId("estimate-rent-range")).toHaveText("₹36,332 to ₹45,207");
  await expect(page.getByTestId("estimate-sale-range")).toHaveText("₹1,43,99,224 to ₹1,85,59,821");
  await expect(page.getByTestId("estimate-rent-basis")).toContainText("24 listings in Sample Nagar (fictional)");
  await expect(page.getByTestId("estimate-rent-basis")).toContainText("made up for the demo");
  await expect(page.getByTestId("estimate-rent")).toContainText("80% range from a regression");

  await expect(page.getByTestId("option-extra_bedroom-rent")).toContainText("+₹4,944 to +₹10,860");
  await expect(page.getByTestId("option-rentable_ground_floor-rent")).toContainText("the design has one floor");
  await expect(page.getByTestId("value-notes")).toContainText("no licensed rent or price dataset");
});

test("rent and resale: a two-floor villa can let its ground floor, and the range can go below zero", async ({ page }) => {
  await page.goto("/projects/sample-villa/value");
  await expect(page.getByTestId("option-rentable_ground_floor-rent")).toContainText("−₹11,154 to +₹16,165");
  await expect(page.getByTestId("estimate-rent")).toContainText("outside the listed areas");
});

test("rent and resale tab is reachable from the project tabs", async ({ page }) => {
  await page.goto("/projects/sample-2bhk/boq");
  await page.getByRole("link", { name: "Rent & resale" }).click();
  await expect(page).toHaveURL(/\/projects\/sample-2bhk\/value$/);
  await expect(page.getByRole("link", { name: "Rent & resale" })).toHaveAttribute("aria-current", "page");
});
