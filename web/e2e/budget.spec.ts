import { expect, test } from "@playwright/test";

test("quoted against budget per stage, kept in this browser", async ({ page }) => {
  const writes: string[] = [];
  page.on("request", (r) => {
    if (r.method() !== "GET") writes.push(`${r.method()} ${r.url()}`);
  });
  await page.goto("/projects/sample-2bhk/quotes");
  await expect(page.getByTestId("sample-banner")).toContainText("SAMPLE DATA");
  await expect(page.getByTestId("stage-quoted-structure")).toHaveText("₹2,64,800");
  await expect(page.getByTestId("unstaged-quoted")).toContainText("₹67,250");
  await expect(page.getByTestId("budget-panel")).toContainText("kept only in this browser");

  await page.getByTestId("budget-input-structure").fill("2,50,000");
  await expect(page.getByTestId("stage-status-structure")).toHaveText("₹14,800 over (5.9%)");
  await page.getByTestId("budget-input-masonry").fill("2,50,000");
  await expect(page.getByTestId("stage-status-masonry")).toHaveText("₹2,950 under (1.2%)");

  await page.reload();
  await expect(page.getByTestId("budget-input-structure")).toHaveValue("2,50,000");
  await page.getByTestId("budget-clear").click();
  await expect(page.getByTestId("stage-status-structure")).toHaveText("No budget set");
  await page.reload();
  await expect(page.getByTestId("budget-input-structure")).toHaveValue("");
  expect(writes).toEqual([]);
});

test("a bad amount is refused", async ({ page }) => {
  await page.goto("/projects/sample-2bhk/quotes");
  await page.getByTestId("budget-input-masonry").fill("abc");
  await expect(page.getByTestId("budget-error-masonry")).toBeVisible();
  await page.reload();
  await expect(page.getByTestId("budget-input-masonry")).toHaveValue("");
});
