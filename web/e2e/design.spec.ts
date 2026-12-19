import { expect, test } from "@playwright/test";

test("home shows the sample banner and both sample projects", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByTestId("sample-banner")).toContainText("SAMPLE DATA");
  await expect(page.getByTestId("project-sample-2bhk")).toBeVisible();
  await expect(page.getByTestId("project-sample-villa")).toBeVisible();
});

test("2BHK design: plan, exact measurements of a door, stats and 3D", async ({ page }) => {
  await page.goto("/");
  await page.getByTestId("project-sample-2bhk").click();
  await expect(page.getByRole("img", { name: "Floor 0 plan" })).toBeVisible();
  await expect(page.getByTestId("floor-stats")).toContainText("99.0 m²");
  await expect(page.getByTestId("floor-stats")).toContainText("74.2 m");

  await page.locator("[data-element-id=f0_d_kitchen] [data-hit]").click();
  const details = page.getByTestId("element-details");
  await expect(details).toContainText("Door f0_d_kitchen");
  await expect(details).toContainText("0.90 m");
  await expect(details).toContainText("3.50 m");

  await page.locator("[data-element-id=f0_kitchen] polygon").click();
  await expect(details).toContainText("4.00 × 5.00 m");
  await expect(details).toContainText("20.00 m²");

  await page.getByRole("tab", { name: "3D" }).click();
  await expect(page.getByTestId("house-3d").locator("canvas")).toBeVisible();
});

test("villa: switching to the first floor shows its six rooms", async ({ page }) => {
  await page.goto("/projects/sample-villa/designs/1");
  await page.getByRole("button", { name: "Floor 1" }).click();
  await expect(page.getByRole("img", { name: "Floor 1 plan" })).toBeVisible();
  await expect(page.getByTestId("floor-stats")).toContainText("120.0 m²");
  await expect(page.locator("[data-element-id=g1_master_bed]")).toBeVisible();
});

test("unknown project and bad version show clear errors", async ({ page }) => {
  await page.goto("/projects/nope/designs/1");
  await expect(page.getByTestId("error")).toContainText("no sample project");
  await page.goto("/projects/sample-2bhk/designs/abc");
  await expect(page.getByTestId("error")).toContainText("whole number");
});

test("project tabs load without errors", async ({ page }) => {
  for (const tab of ["boq", "care", "deviations", "studio"]) {
    await page.goto(`/projects/sample-2bhk/${tab}`);
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
    await expect(page.getByTestId("error")).toHaveCount(0);
  }
});

test("new project: checks the form, then says it needs the live API", async ({ page }) => {
  await page.goto("/projects/new");
  await page.getByRole("button", { name: "Generate design" }).click();
  await expect(page.getByText("Describe the house in at least a few words")).toBeVisible();
  await expect(page.getByText("= 9.14 × 12.19 m")).toBeVisible();
  await page.getByRole("textbox").last().fill("G+1, three bedrooms, puja room in the north-east");
  await page.getByRole("button", { name: "Generate design" }).click();
  await expect(page.getByTestId("error")).toContainText("Not available in sample mode");
});
