import { expect, test } from "@playwright/test";

test("renovation: draft plan from a sketch and priced changes, marked as sample data", async ({ page }) => {
  await page.goto("/projects/sample-2bhk/renovation");
  await expect(page.getByTestId("sample-banner")).toBeVisible();
  await expect(page.getByRole("heading", { level: 1, name: "Renovation" })).toBeVisible();

  // Real output of agents/renovation on the made-up sketch and changes in agents/renovation/sample.py.
  await expect(page.getByTestId("renovation-check")).toContainText("passes the plan checks");
  await expect(page.getByTestId("renovation-check")).toContainText("Living room, Kitchen, Bedroom, Toilet, Passage");
  await expect(page.getByTestId("renovation-total")).toContainText("₹36,441 to ₹49,303");
  await expect(page.getByTestId("renovation-lines")).toContainText("Flooring, toilets and wet areas");
  await expect(page.getByTestId("renovation-lines")).toContainText("MCGM Unified Schedule of Rates 2018");
  await expect(page.getByTestId("renovation-not-priced")).toContainText("no cited rate for windows");
  await expect(page.getByTestId("renovation-notes")).toContainText("upper bound");
});

test("renovation tab is reachable from the project tabs", async ({ page }) => {
  await page.goto("/projects/sample-2bhk/boq");
  await page.getByRole("link", { name: "Renovation" }).click();
  await expect(page).toHaveURL(/\/projects\/sample-2bhk\/renovation$/);
  await expect(page.getByRole("link", { name: "Renovation" })).toHaveAttribute("aria-current", "page");
});

test("renovation: a project without a sample says so", async ({ page }) => {
  await page.goto("/projects/sample-villa/renovation");
  await expect(page.getByText("No sample renovation for this project.")).toBeVisible();
});
