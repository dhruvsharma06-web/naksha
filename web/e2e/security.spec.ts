import { expect, test, type Page } from "@playwright/test";

// Front-end security checks (S4.1): response headers, rendering with the CSP on, file previews,
// and refusal of unsafe links and files. The CSP is never bypassed here.

const PAGES = [
  "/",
  "/projects/new",
  "/editor",
  "/projects/sample-2bhk/designs/1",
  "/projects/sample-2bhk/boq",
  "/projects/sample-2bhk/quotes",
  "/projects/sample-2bhk/value",
  "/projects/sample-2bhk/care",
  "/projects/sample-2bhk/deviations",
  "/projects/sample-2bhk/studio",
];

const TINY_PDF = Buffer.from(
  "%PDF-1.4\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n2 0 obj<</Type/Pages/Kids[3 0 R]/Count 1>>endobj\n" +
    "3 0 obj<</Type/Page/Parent 2 0 R/MediaBox[0 0 200 200]>>endobj\ntrailer<</Root 1 0 R>>\n%%EOF\n",
);

// A real JPEG drawn in the browser (800 x 600), so the test needs no binary fixture.
async function canvasJpeg(page: Page): Promise<Buffer> {
  const b64 = await page.evaluate(async () => {
    const c = document.createElement("canvas");
    c.width = 800;
    c.height = 600;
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

/** Collects CSP violations from the console and from securitypolicyviolation events. */
async function watchCsp(page: Page): Promise<() => Promise<string[]>> {
  const fromConsole: string[] = [];
  page.on("console", (m) => {
    if (m.type() === "error" && /Content Security Policy|Refused to (load|execute|apply|connect|create|frame)/i.test(m.text())) {
      fromConsole.push(m.text());
    }
  });
  await page.addInitScript(() => {
    const w = window as unknown as { __csp: string[] };
    w.__csp = [];
    document.addEventListener("securitypolicyviolation", (e) => {
      w.__csp.push(`${e.violatedDirective} ${e.blockedURI}`);
    });
  });
  return async () => {
    const fromEvents = await page.evaluate(() => (window as unknown as { __csp?: string[] }).__csp ?? []);
    return [...fromConsole.splice(0), ...fromEvents];
  };
}

test("security: every page sends the security headers", async ({ page }) => {
  for (const path of PAGES) {
    const res = await page.request.get(path);
    expect(res.status(), path).toBe(200);
    const h = res.headers();
    const csp = h["content-security-policy"];
    expect(csp, path).toContain("default-src 'self'");
    expect(csp, path).toContain("script-src 'self' 'unsafe-inline';");
    expect(csp, path).toContain("object-src blob:");
    expect(csp, path).toContain("frame-ancestors 'none'");
    expect(csp, path).toContain("connect-src 'self' https://*.amazonaws.com");
    expect(csp, path).not.toContain("unsafe-eval");
    expect(h["x-content-type-options"], path).toBe("nosniff");
    expect(h["referrer-policy"], path).toBe("strict-origin-when-cross-origin");
    expect(h["x-frame-options"], path).toBe("DENY");
    expect(h["permissions-policy"], path).toContain("camera=()");
    expect(h["permissions-policy"], path).toContain("microphone=()");
    expect(h["permissions-policy"], path).toContain("geolocation=()");
    expect(h["cross-origin-opener-policy"], path).toBe("same-origin");
    expect(h["strict-transport-security"], path).toBe("max-age=31536000");
    expect(h["x-powered-by"], path).toBeUndefined();
  }
});

test("security: static scripts carry nosniff and no x-powered-by", async ({ page }) => {
  const html = await (await page.request.get("/")).text();
  const src = /src="(\/_next\/static\/[^"]+\.js)"/.exec(html)?.[1];
  expect(src).toBeDefined();
  const res = await page.request.get(src!);
  expect(res.status()).toBe(200);
  const h = res.headers();
  expect(h["x-content-type-options"]).toBe("nosniff");
  expect(h["content-security-policy"]).toBeDefined();
  expect(h["x-powered-by"]).toBeUndefined();
});

test("security: design page renders the 2D plan and the 3D canvas with the CSP on", async ({ page }) => {
  const violations = await watchCsp(page);
  await page.goto("/projects/sample-2bhk/designs/1");
  await expect(page.getByRole("img", { name: "Floor 0 plan" })).toBeVisible();
  await page.getByRole("tab", { name: "3D" }).click();
  await expect(page.getByTestId("house-3d").locator("canvas")).toBeVisible();
  await page.waitForTimeout(500);
  expect(await violations()).toEqual([]);
});

test("security: every sample page loads with no CSP violation", async ({ page }) => {
  const violations = await watchCsp(page);
  const found: { path: string; violations: string[] }[] = [];
  for (const path of PAGES) {
    await page.goto(path);
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
    await page.waitForTimeout(300);
    found.push({ path, violations: await violations() });
  }
  expect(found.filter((f) => f.violations.length > 0)).toEqual([]);
});

test("security: blob: previews of a photo and a PDF work under the CSP", async ({ page }) => {
  const violations = await watchCsp(page);
  await page.goto("/projects/sample-2bhk/studio");
  await page
    .getByLabel("Room photo (for restyle, recolour and palette)")
    .setInputFiles({ name: "room.jpg", mimeType: "image/jpeg", buffer: await canvasJpeg(page) });
  await expect(page.getByTestId("room-photo-preview")).toBeVisible();
  await page.waitForTimeout(300);
  expect(await violations()).toEqual([]);

  await page.goto("/editor");
  await page
    .getByLabel("Photo or PDF of a floor plan")
    .setInputFiles({ name: "plan.pdf", mimeType: "application/pdf", buffer: TINY_PDF });
  await expect(page.getByTestId("plan-file-error")).toHaveCount(0);
  await expect(page.getByTestId("plan-file-preview")).toHaveCount(1);
  await page.waitForTimeout(300);
  expect(await violations()).toEqual([]);
});

test("security: quotes benchmark links are https only and open with noopener", async ({ page }) => {
  await page.goto("/projects/sample-2bhk/quotes");
  const links = page.locator('[data-testid^="quote-line-"] a');
  await expect(links.first()).toBeVisible();
  const n = await links.count();
  expect(n).toBeGreaterThan(0);
  for (let i = 0; i < n; i++) {
    expect(await links.nth(i).getAttribute("href")).toMatch(/^https:\/\//);
    expect(await links.nth(i).getAttribute("rel")).toContain("noopener");
  }
});

test("security: a javascript: source_url from data is shown as text, not a link", async ({ page }) => {
  let lineNo = 0;
  let source = "";
  await page.route("**/sample/quote_check_sample.json", async (route) => {
    const res = await route.fetch();
    const j = await res.json();
    const line = j["sample-2bhk"].check.lines.find((l: { benchmark: unknown }) => l.benchmark);
    line.benchmark.source_url = "javascript:alert(document.domain)";
    lineNo = line.line_no;
    source = line.benchmark.source;
    await route.fulfill({ response: res, json: j });
  });
  await page.goto("/projects/sample-2bhk/quotes");
  await expect.poll(() => lineNo).toBeGreaterThan(0); // the fixture is fetched after load
  const row = page.getByTestId(`quote-line-${lineNo}`);
  await expect(row).toBeVisible();
  await expect(row.locator("a")).toHaveCount(0);
  await expect(row).toContainText(source);
  await expect(page.locator('a[href^="javascript:"]')).toHaveCount(0);
});

test("security: the editor refuses a non-JSON file before reading it", async ({ page }) => {
  await page.goto("/editor");
  await page.getByLabel("Import JSON").setInputFiles({ name: "notes.txt", mimeType: "text/plain", buffer: Buffer.from("hello") });
  await expect(page.getByRole("alert").filter({ hasText: "Pick a .json" })).toHaveText("Pick a .json plan_json file.");
});

test("security: a renamed file is refused by its contents", async ({ page }) => {
  await page.goto("/projects/sample-2bhk/studio");
  await page.getByLabel("Room photo (for restyle, recolour and palette)").setInputFiles({
    name: "fake.jpg",
    mimeType: "image/jpeg",
    buffer: Buffer.from("MZ\x90\x00 not an image at all"),
  });
  await expect(page.getByTestId("room-photo-error")).toHaveText(
    "This file does not look like a JPEG file; it may be renamed or damaged.",
  );
  await expect(page.getByTestId("room-photo-preview")).toHaveCount(0);
});
