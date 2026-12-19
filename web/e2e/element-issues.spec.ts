import { expect, test } from "@playwright/test";

test("open deviations are marked and listed for the clicked element", async ({ page }) => {
  await page.goto("/projects/sample-2bhk/designs/1");
  await expect(page.locator("[data-deviation-marker=f0_c4]")).toHaveCount(1);
  await expect(page.locator("[data-deviation-marker=f0_d_toilet]")).toHaveCount(1);
  await expect(page.locator("[data-deviation-marker=f0_win_kitchen]")).toHaveCount(0);
  await expect(page.getByTestId("deviation-legend")).toContainText("Open site deviations: 2");

  // the marker sits over the door but does not block the click
  await page.locator("[data-element-id=f0_d_toilet] [data-hit]").click();
  await expect(page.getByTestId("element-details")).toContainText("Door f0_d_toilet");
  const devs = page.getByTestId("element-deviations");
  await expect(devs).toContainText("Fix this week");
  await expect(devs).toContainText("25 cm");
  await expect(devs).toContainText("open");
  await expect(devs).toContainText("sample-photo-2bhk-002");
  await expect(page.getByTestId("element-findings")).toContainText("No rule or Vastu findings for this element.");
});

test("a room lists its findings", async ({ page }) => {
  await page.goto("/projects/sample-2bhk/designs/1");
  await page.locator("[data-element-id=f0_bed2] polygon").click();
  await expect(page.getByTestId("element-findings").locator("li")).toHaveCount(2);
});

test("fixed deviations are not marked; markers follow the floor", async ({ page }) => {
  await page.goto("/projects/sample-villa/designs/1");
  await expect(page.locator("[data-element-id=g0_d_entrance]")).toBeVisible();
  await expect(page.locator("[data-deviation-marker=g0_d_entrance]")).toHaveCount(0);
  await page.getByRole("button", { name: "Floor 1" }).click();
  await expect(page.locator("[data-deviation-marker=g1_win_master]")).toHaveCount(1);
});

test("deviations that fail to load do not break the design", async ({ page }) => {
  await page.route("**/sample/deviation_sample.json", (route) => route.fulfill({ status: 500, body: "boom" }));
  await page.goto("/projects/sample-2bhk/designs/1");
  await expect(page.getByRole("img", { name: "Floor 0 plan" })).toBeVisible();
  await page.locator("[data-element-id=f0_kitchen] polygon").click();
  await expect(page.getByTestId("element-deviations")).toContainText("Could not load site deviations");
});

test("a deviation on an element not in the design is noted", async ({ page }) => {
  await page.route("**/sample/deviation_sample.json", async (route) => {
    const res = await route.fetch();
    const data = await res.json();
    data["sample-2bhk"].push({
      photo_id: "sample-photo-2bhk-099",
      element_id: "zz_missing",
      expected: null,
      observed: null,
      offset_cm: 3,
      severity: "note",
      status: "open",
    });
    await route.fulfill({ response: res, json: data });
  });
  await page.goto("/projects/sample-2bhk/designs/1");
  await expect(page.getByTestId("unplaced-deviations")).toContainText("1 site deviation");
});

test("3D view shows with flagged elements", async ({ page }) => {
  await page.goto("/projects/sample-2bhk/designs/1");
  await page.getByRole("tab", { name: "3D" }).click();
  await expect(page.getByTestId("house-3d").locator("canvas")).toBeVisible();
  await expect(page.getByTestId("error")).toHaveCount(0);
});
