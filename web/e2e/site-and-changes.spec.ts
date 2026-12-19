import { expect, test, type Page } from "@playwright/test";

// A small real JPEG, drawn in the browser so the test needs no binary fixture.
async function sitePhoto(page: Page): Promise<Buffer> {
  const b64 = await page.evaluate(async () => {
    const c = document.createElement("canvas");
    c.width = 1600;
    c.height = 1200;
    const g = c.getContext("2d")!;
    g.fillStyle = "#9a8f80";
    g.fillRect(0, 0, c.width, c.height);
    const blob = await new Promise<Blob>((ok) => c.toBlob((b) => ok(b!), "image/jpeg", 0.6));
    const bytes = new Uint8Array(await blob.arrayBuffer());
    let s = "";
    for (const x of bytes) s += String.fromCharCode(x);
    return btoa(s);
  });
  return Buffer.from(b64, "base64");
}

test("design page: 'Ask for a change' is shown but cannot send in sample mode", async ({ page }) => {
  await page.goto("/projects/sample-2bhk/designs/1");
  const box = page.getByTestId("change-request");
  await expect(box.getByText("Ask for a change")).toBeVisible();
  await expect(box.getByText("version 1 stays as it is")).toBeVisible();
  await expect(page.getByTestId("change-text")).toBeDisabled();
  await expect(box.getByRole("button", { name: "Make new version" })).toBeDisabled();
  await expect(page.getByTestId("change-sample-note")).toContainText("Changes need the live API");
  await expect(page.getByTestId("sample-banner")).toBeVisible();
});

test("deviations page: a site photo previews in sample mode but is not sent", async ({ page }) => {
  await page.goto("/projects/sample-2bhk/deviations");
  const panel = page.getByTestId("site-photo");
  await expect(panel.getByRole("heading", { name: "Add a site photo" })).toBeVisible();
  const upload = panel.getByRole("button", { name: "Upload" });
  await expect(upload).toBeDisabled();
  await expect(page.getByTestId("site-photo-sample-note")).toContainText("Uploading needs the live API");

  // No request may leave for an upload in sample mode.
  const sent: string[] = [];
  page.on("request", (r) => {
    if (r.method() !== "GET") sent.push(`${r.method()} ${r.url()}`);
  });

  const input = panel.locator('input[type="file"]');
  await input.setInputFiles({ name: "slab.jpg", mimeType: "image/jpeg", buffer: await sitePhoto(page) });
  await expect(page.getByTestId("site-photo-pick-preview")).toBeVisible();
  await expect(page.getByTestId("site-photo-pick-caption")).toContainText("slab.jpg");
  await expect(page.getByTestId("site-photo-pick-caption")).toContainText("1600 × 1200 px · stays in this browser");
  await expect(page.getByTestId("site-photo-pick-caption")).not.toContainText("would be sent as");
  await expect(upload).toBeDisabled();

  await input.setInputFiles({ name: "notes.pdf", mimeType: "application/pdf", buffer: Buffer.from("%PDF-1.4\n%%EOF\n") });
  await expect(page.getByTestId("site-photo-pick-error")).toHaveText("Pick a JPEG, PNG or WebP file.");
  await expect(page.getByTestId("site-photo-pick-preview")).toHaveCount(0);

  // The deviations list still loads under the panel.
  await expect(page.getByText(/is off by \d+ cm/).first()).toBeVisible();
  expect(sent).toEqual([]);
});
