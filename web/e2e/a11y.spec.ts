import { expect, test, type Page } from "@playwright/test";

// Accessibility checks (S4.1), written with Playwright alone so no new package is needed.
// They cover WCAG 2.1 AA points that can be tested from the page itself:
// - 1.4.3 contrast of text (4.5:1, or 3:1 for large text),
// - 1.3.1 / 4.1.2 names for form fields, buttons and links, alt text for images,
// - 2.4.1 a way past the header (skip link) and a main landmark, 2.4.6 one h1 and no skipped levels,
// - 3.1.1 the page language, 2.4.7 a visible focus indicator, 2.1.1 the plan usable by keyboard.
// Not covered here: screen-reader wording, zoom to 400%, motion, and the 3D canvas itself.

const PAGES = [
  "/",
  "/projects/new",
  "/editor",
  "/projects/sample-2bhk/designs/1",
  "/projects/sample-2bhk/boq",
  "/projects/sample-2bhk/quotes",
  "/projects/sample-2bhk/value",
  "/projects/sample-2bhk/renovation",
  "/projects/sample-2bhk/care",
  "/projects/sample-2bhk/deviations",
  "/projects/sample-2bhk/studio",
];

type Problem = { rule: string; detail: string };

async function audit(page: Page): Promise<Problem[]> {
  return page.evaluate(() => {
    const problems: { rule: string; detail: string }[] = [];
    const visible = (el: Element) => {
      const r = (el as HTMLElement).getBoundingClientRect();
      const s = getComputedStyle(el);
      return r.width > 0 && r.height > 0 && s.visibility !== "hidden" && s.display !== "none";
    };
    const short = (el: Element) => `${el.tagName.toLowerCase()} "${(el.textContent ?? "").trim().slice(0, 40)}"`;

    if (!document.documentElement.lang) problems.push({ rule: "lang", detail: "html has no lang" });
    if (!document.querySelector("main")) problems.push({ rule: "landmark", detail: "no main element" });
    const skip = document.querySelector('a[href="#main"]');
    if (!skip) problems.push({ rule: "skip-link", detail: "no link to #main" });

    const h1s = [...document.querySelectorAll("h1")].filter(visible);
    if (h1s.length !== 1) problems.push({ rule: "h1", detail: `${h1s.length} visible h1` });
    let last = 0;
    for (const h of document.querySelectorAll("h1, h2, h3, h4, h5, h6")) {
      if (!visible(h)) continue;
      const level = Number(h.tagName[1]);
      if (last && level > last + 1) problems.push({ rule: "heading-order", detail: `${short(h)} after h${last}` });
      last = level;
    }

    const nameOf = (el: Element): string => {
      const aria = el.getAttribute("aria-label");
      if (aria?.trim()) return aria;
      const by = el.getAttribute("aria-labelledby");
      if (by) {
        const text = by
          .split(/\s+/)
          .map((id) => document.getElementById(id)?.textContent ?? "")
          .join(" ");
        if (text.trim()) return text;
      }
      const id = el.getAttribute("id");
      if (id) {
        const label = document.querySelector(`label[for="${CSS.escape(id)}"]`);
        if (label?.textContent?.trim()) return label.textContent;
      }
      const wrap = el.closest("label");
      if (wrap?.textContent?.trim()) return wrap.textContent;
      return el.getAttribute("title") ?? "";
    };

    for (const el of document.querySelectorAll("input, select, textarea")) {
      const type = el.getAttribute("type");
      if (type === "hidden" || (!visible(el) && type !== "file")) continue;
      if (!nameOf(el).trim()) problems.push({ rule: "field-name", detail: `${el.tagName.toLowerCase()}#${el.id} ${type ?? ""}` });
    }
    for (const el of document.querySelectorAll("button, a[href], [role=button]")) {
      if (!visible(el)) continue;
      const text = (el.textContent ?? "").trim() || [...el.querySelectorAll("img")].map((i) => i.alt).join("");
      if (!text && !nameOf(el).trim()) problems.push({ rule: "control-name", detail: el.outerHTML.slice(0, 80) });
    }
    for (const img of document.querySelectorAll("img")) {
      if (!img.hasAttribute("alt")) problems.push({ rule: "img-alt", detail: img.src.slice(-40) });
    }

    // Contrast of every visible text run against the first solid background behind it.
    // Tailwind 4 colours are oklch(); a 1 x 1 canvas turns any CSS colour into sRGB bytes.
    const ctx = document.createElement("canvas").getContext("2d", { willReadFrequently: true })!;
    const rgba = (c: string) => {
      if (!c || c === "transparent") return [0, 0, 0, 0];
      ctx.clearRect(0, 0, 1, 1);
      ctx.fillStyle = "#000";
      ctx.fillStyle = c;
      ctx.fillRect(0, 0, 1, 1);
      const [r, g, b, a] = ctx.getImageData(0, 0, 1, 1).data;
      return [r, g, b, a / 255];
    };
    const lum = ([r, g, b]: number[]) => {
      const f = (v: number) => {
        const s = v / 255;
        return s <= 0.03928 ? s / 12.92 : ((s + 0.055) / 1.055) ** 2.4;
      };
      return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b);
    };
    const background = (el: Element | null): number[] | null => {
      const layers: number[][] = [];
      for (let e = el; e; e = e.parentElement) {
        const s = getComputedStyle(e);
        if (s.backgroundImage !== "none") return null; // gradients and pictures: not judged here
        const c = rgba(s.backgroundColor);
        if (c && c[3] > 0) {
          layers.push(c);
          if (c[3] >= 1) break;
        }
      }
      let out = [255, 255, 255];
      for (const c of layers.reverse()) out = out.map((v, i) => v * (1 - c[3]) + c[i] * c[3]);
      return out;
    };
    const seen = new Set<Element>();
    const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    for (let n = walker.nextNode(); n; n = walker.nextNode()) {
      const el = n.parentElement;
      if (!el || seen.has(el) || !n.textContent?.trim() || !visible(el)) continue;
      if (el.closest("svg, canvas, [aria-hidden=true]")) continue;
      seen.add(el);
      const s = getComputedStyle(el);
      const fg = rgba(s.color);
      const bg = background(el);
      if (!fg || !bg) continue;
      const fgMixed = fg.slice(0, 3).map((v, i) => v * fg[3] + bg[i] * (1 - fg[3]));
      const [hi, lo] = [lum(fgMixed), lum(bg)].sort((a, b) => b - a);
      const ratio = (hi + 0.05) / (lo + 0.05);
      const size = parseFloat(s.fontSize);
      const large = size >= 24 || (size >= 18.66 && Number(s.fontWeight) >= 700);
      const need = large ? 3 : 4.5;
      if (el.closest("button:disabled, input:disabled, select:disabled, textarea:disabled")) continue; // exempt in WCAG
      if (ratio < need - 0.01) {
        problems.push({ rule: "contrast", detail: `${ratio.toFixed(2)} < ${need}: ${short(el)} (${el.className})`.slice(0, 160) });
      }
    }
    return problems;
  });
}

for (const path of PAGES) {
  test(`a11y: ${path}`, async ({ page }) => {
    await page.goto(path);
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
    await page.waitForTimeout(500);
    const problems = await audit(page);
    expect(problems, JSON.stringify(problems, null, 1)).toEqual([]);
  });
}

test("a11y: the skip link is the first stop and moves focus to the main content", async ({ page, isMobile }) => {
  test.skip(isMobile, "keyboard check runs on desktop");
  await page.goto("/projects/sample-2bhk/boq");
  await page.keyboard.press("Tab");
  const skip = page.getByRole("link", { name: "Skip to main content" });
  await expect(skip).toBeFocused();
  await expect(skip).toBeVisible();
  await page.keyboard.press("Enter");
  await expect(page.locator("#main")).toBeFocused();
});

test("a11y: focus is visible on links, buttons and fields", async ({ page, isMobile }) => {
  test.skip(isMobile, "keyboard check runs on desktop");
  await page.goto("/projects/sample-2bhk/quotes");
  await expect(page.getByTestId("quote-check")).toBeVisible();
  for (let i = 0; i < 12; i++) {
    await page.keyboard.press("Tab");
    const style = await page.evaluate(() => {
      const el = document.activeElement as HTMLElement | null;
      if (!el || el === document.body) return null;
      const s = getComputedStyle(el);
      return { tag: el.tagName, outline: `${s.outlineStyle} ${s.outlineWidth}`, shadow: s.boxShadow };
    });
    if (!style) continue;
    const shown = !style.outline.startsWith("none") && !style.outline.endsWith(" 0px");
    expect(shown || style.shadow !== "none", JSON.stringify(style)).toBe(true);
  }
});

test("a11y: a plan element can be chosen with the keyboard", async ({ page, isMobile }) => {
  test.skip(isMobile, "keyboard check runs on desktop");
  await page.goto("/projects/sample-2bhk/designs/1");
  const picker = page.getByLabel("Choose an element");
  await picker.focus();
  await picker.selectOption({ index: 1 });
  await expect(page.getByTestId("element-details")).toBeVisible();
});
