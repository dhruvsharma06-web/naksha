import { expect, test } from "@playwright/test";

test("quotes page: the sample quote is checked, three lines flagged, and nothing can be sent", async ({ page }) => {
  const sent: string[] = [];
  page.on("request", (r) => {
    if (r.method() !== "GET") sent.push(`${r.method()} ${r.url()}`);
  });

  await page.goto("/projects/sample-2bhk/quotes");
  await expect(page.getByTestId("sample-banner")).toBeVisible();
  await expect(page.getByRole("link", { name: "Quotes" })).toBeVisible();
  const check = page.getByTestId("quote-check");
  await expect(check.getByText("Sample Builders (fictional)").first()).toBeVisible();

  // Real output of agents/cost on fixtures/quote_sample.json.
  await expect(page.getByTestId("stat-above")).toHaveText("3");
  for (const n of [2, 5, 11]) {
    await expect(page.getByTestId(`quote-line-${n}`)).toHaveAttribute("data-status", "above_range");
    await expect(page.getByTestId(`quote-gap-${n}`)).toContainText("over");
  }
  await expect(page.getByTestId("quote-gap-2")).toHaveText("₹19,367 (9.2%) over");
  await expect(page.getByTestId("quote-line-1")).toHaveAttribute("data-status", "within_range");
  await expect(page.getByTestId("quote-line-14")).toContainText("No benchmark");
  await expect(page.getByTestId("quote-line-9")).toContainText("more than the BOQ");
  await expect(page.getByTestId("quote-line-8")).toContainText("is not rate × quantity");
  await expect(page.getByTestId("quote-line-2")).toContainText("R2-CS-CW-7-c");
  await expect(page.getByTestId("quote-notes")).toContainText("not escalated");

  const offer = page.getByTestId("counter-offer");
  await expect(page.getByTestId("counter-saving")).toHaveText("₹79,275");
  await expect(page.getByTestId("counter-message")).toHaveValue(/We propose Rs 11,790 per cum/);
  await expect(page.getByTestId("counter-message")).not.toBeEditable();
  await expect(page.getByTestId("counter-sample-note")).toContainText("not sent anywhere");
  await expect(offer.getByRole("button", { name: "Approve and send" })).toBeDisabled();

  expect(sent).toEqual([]);
});

test("quotes page: a sample project without a quote says so", async ({ page }) => {
  await page.goto("/projects/sample-villa/quotes");
  await expect(page.getByText("No sample quote for this project.")).toBeVisible();
});
