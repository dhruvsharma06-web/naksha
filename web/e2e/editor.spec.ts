import { expect, test } from "@playwright/test";

test.beforeEach(async ({ page }) => {
  await page.goto("/editor");
  await page.evaluate(() => window.localStorage.clear());
  await page.reload();
});

test("draw two rooms, add a door between them and an entrance, export is allowed", async ({ page }) => {
  await page.getByRole("button", { name: "New blank" }).click();
  await page.getByTestId("new-room-type").selectOption("living");
  await page.getByTestId("add-room").click();
  await page.getByTestId("new-room-type").selectOption("kitchen");
  await page.getByTestId("new-room-w").fill("3");
  await page.getByTestId("new-room-w").press("Enter");
  await page.getByTestId("add-room").click();
  await expect(page.getByTestId("editor-stats")).toContainText("2 rooms");
  // 3.6 x 3.6 + 3.0 x 3.6
  await expect(page.getByTestId("editor-stats")).toContainText("23.8 m²");

  // shared wall between the rooms at x = 3.6
  await page.locator("[data-element-id=w0_v360_0_360]").click();
  await expect(page.getByTestId("wall-panel")).toContainText("interior");
  await page.getByTestId("add-door").click();
  // front wall along y = 0
  await page.locator("[data-element-id=w0_h0_0_660]").click();
  await expect(page.getByTestId("wall-panel")).toContainText("exterior");
  await page.getByTestId("add-door").click();

  await expect(page.getByTestId("editor-stats")).toContainText("2 doors");
  await expect(page.getByTestId("editor-checks")).toContainText("No problems found");
  await expect(page.getByTestId("export")).toBeEnabled();
});

test("resizing a room into its neighbour is reported as an overlap", async ({ page }) => {
  await page.getByRole("button", { name: "New blank" }).click();
  await page.getByTestId("add-room").click();
  await page.getByTestId("add-room").click();
  await page.locator("[data-element-id=f0_bedroom1] polygon").click();
  await page.getByTestId("room-w").fill("5");
  await page.getByTestId("room-w").press("Enter");
  await expect(page.getByTestId("editor-checks")).toContainText("Rooms overlap by 5.04 m²");
  // a plan with problems cannot be exported
  await expect(page.getByTestId("export")).toBeDisabled();
});

test("a sample-based draft is marked, and replacing work asks first", async ({ page }) => {
  await page.getByRole("button", { name: "Load sample 2BHK" }).click();
  await expect(page.getByTestId("sample-source")).toContainText("SAMPLE-BASED");

  page.once("dialog", (d) => d.dismiss());
  await page.getByRole("button", { name: "New blank" }).click();
  await expect(page.getByTestId("editor-stats")).toContainText("7 rooms");

  page.once("dialog", (d) => d.accept());
  await page.getByRole("button", { name: "New blank" }).click();
  await expect(page.getByTestId("sample-source")).toHaveCount(0);
  await expect(page.getByText("Add a room on the right")).toBeVisible();
});

test("loading the villa keeps its open-plan living room and floors", async ({ page }) => {
  await page.getByRole("button", { name: "Load sample villa" }).click();
  await expect(page.getByText("g0_dining ↔ g0_living")).toBeVisible();
  await expect(page.getByTestId("editor-checks")).toContainText("No problems found");
  await page.getByRole("button", { name: "Floor 1" }).click();
  await expect(page.getByTestId("editor-stats")).toContainText("6 rooms");
});

test("the draft survives a reload", async ({ page }) => {
  await page.getByRole("button", { name: "Load sample 2BHK" }).click();
  await expect(page.getByTestId("editor-stats")).toContainText("7 rooms");
  await page.reload();
  await expect(page.getByTestId("editor-stats")).toContainText("7 rooms");
});
