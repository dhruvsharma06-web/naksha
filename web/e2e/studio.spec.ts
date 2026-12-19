import { expect, test, type Page } from "@playwright/test";

// A real JPEG of a phone-photo size, drawn in the browser so the test needs no binary fixture.
async function phonePhoto(page: Page): Promise<Buffer> {
  const b64 = await page.evaluate(async () => {
    const c = document.createElement("canvas");
    c.width = 4032;
    c.height = 3024;
    const g = c.getContext("2d")!;
    g.fillStyle = "#c8b89a";
    g.fillRect(0, 0, c.width, c.height);
    const blob = await new Promise<Blob>((ok) => c.toBlob((b) => ok(b!), "image/jpeg", 0.6));
    const bytes = new Uint8Array(await blob.arrayBuffer());
    let s = "";
    for (const x of bytes) s += String.fromCharCode(x);
    return btoa(s);
  });
  return Buffer.from(b64, "base64");
}

const TINY_PDF = Buffer.from(
  "%PDF-1.4\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n2 0 obj<</Type/Pages/Kids[3 0 R]/Count 1>>endobj\n" +
    "3 0 obj<</Type/Page/Parent 2 0 R/MediaBox[0 0 200 200]>>endobj\ntrailer<</Root 1 0 R>>\n%%EOF\n",
);

test("studio: sample banner, rooms from the design, every Generate button waits on its change request", async ({ page }) => {
  await page.goto("/projects/sample-2bhk/studio");
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Design Studio");
  await expect(page.getByTestId("sample-banner")).toBeVisible();
  await expect(page.getByTestId("studio-preview-note")).toContainText("Nothing on this page is sent anywhere yet");
  await expect(page.getByRole("link", { name: "Studio" })).toHaveClass(/border-amber-600/);

  await expect(page.getByTestId("studio-room").locator("option", { hasText: "Kitchen (ground)" })).toHaveCount(1);

  for (const feature of ["restyle", "recolour", "palette", "exterior"]) {
    const card = page.getByTestId(`studio-${feature}`);
    await expect(card.getByRole("button", { name: "Generate" })).toBeDisabled();
    await expect(page.getByTestId(`waits-${feature}`)).toContainText(/^Waits on CR-15/);
  }
});

test("studio: a phone photo previews locally with the size it would be sent at; other files are refused", async ({ page }) => {
  await page.goto("/projects/sample-2bhk/studio");
  const input = page.getByLabel("Room photo (for restyle, recolour and palette)");

  await input.setInputFiles({ name: "notes.txt", mimeType: "text/plain", buffer: Buffer.from("hello") });
  await expect(page.getByTestId("room-photo-error")).toHaveText("Pick a JPEG, PNG or WebP file.");

  await input.setInputFiles({ name: "living.jpg", mimeType: "image/jpeg", buffer: await phonePhoto(page) });
  await expect(page.getByTestId("room-photo-error")).toHaveCount(0);
  await expect(page.getByTestId("room-photo-preview")).toBeVisible();
  await expect(page.getByTestId("room-photo-caption")).toContainText("4032 × 3024 px, would be sent as 2212 × 1659 px");
  await expect(page.getByTestId("room-photo-caption")).toContainText("stays in this browser");
});

test("studio: recolour checks the hex and shows the exact swatch", async ({ page }) => {
  await page.goto("/projects/sample-villa/studio");
  const hex = page.getByTestId("recolour-hex");
  await hex.fill("blue");
  await expect(page.getByTestId("recolour-error")).toBeVisible();
  await hex.fill("#abc");
  await expect(page.getByTestId("recolour-error")).toHaveCount(0);
  await expect(page.getByTestId("recolour-swatch")).toHaveCSS("background-color", "rgb(170, 187, 204)");
});

test("studio: an unknown project still shows the page, with rooms marked unavailable", async ({ page }) => {
  await page.goto("/projects/nope/studio");
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Design Studio");
  await expect(page.getByTestId("studio-room-error")).toContainText("no sample project");
});

test("editor: a plan drawing previews, and Convert waits on CR-17", async ({ page }) => {
  await page.goto("/editor");
  const panel = page.getByTestId("plan-import");
  await expect(panel.getByRole("button", { name: "Convert to plan" })).toBeDisabled();
  await expect(page.getByTestId("waits-plan_import")).toContainText("Waits on CR-15 uploads and CR-17 plan import.");

  await page.getByLabel("Photo or PDF of a floor plan").setInputFiles({ name: "ground-floor.pdf", mimeType: "application/pdf", buffer: TINY_PDF });
  await expect(page.getByTestId("plan-file-error")).toHaveCount(0);
  await expect(page.getByTestId("plan-file-caption")).toContainText("ground-floor.pdf");
  await expect(page.getByTestId("plan-file-preview")).toHaveCount(1);
});
