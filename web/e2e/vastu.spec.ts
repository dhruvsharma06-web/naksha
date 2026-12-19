import { expect, test } from "@playwright/test";

test("2BHK shows building rules and a separate Vastu score", async ({ page }) => {
  await page.goto("/projects/sample-2bhk/designs/1");
  const rules = page.getByTestId("rule-findings");
  const vastu = page.getByTestId("vastu-findings");
  await expect(rules.locator("li")).toHaveCount(5);
  await expect(vastu.locator("li")).toHaveCount(2);
  await expect(page.getByTestId("vastu-score")).toHaveText("80/100");
  await expect(vastu).toContainText("not a building rule");
  await expect(page.getByTestId("sample-banner")).toContainText("SAMPLE DATA");
});

test("villa Vastu score is 50", async ({ page }) => {
  await page.goto("/projects/sample-villa/designs/1");
  await expect(page.getByTestId("vastu-score")).toHaveText("50/100");
});

test("an uncited finding is hidden and counted", async ({ page }) => {
  await page.route("**/sample/findings_sample.json", async (route) => {
    const res = await route.fetch();
    const data = await res.json();
    data["sample-2bhk"].push({
      rule_source: "Complete Vastu Guide (Vastu Sastra)",
      clause: "",
      severity: "warning",
      message: "A Vastu finding with no clause.",
      element_ids: ["f0_kitchen"],
    });
    await route.fulfill({ response: res, json: data });
  });
  await page.goto("/projects/sample-2bhk/designs/1");
  await expect(page.getByTestId("uncited-note")).toContainText("1 finding");
  await expect(page.getByTestId("vastu-score")).toHaveText("80/100");
  await expect(page.getByText("A Vastu finding with no clause.")).toHaveCount(0);
});
