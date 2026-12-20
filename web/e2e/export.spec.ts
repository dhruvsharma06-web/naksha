import { readFileSync } from "node:fs";
import { expect, test, type Page } from "@playwright/test";
import { readGlbJson } from "../lib/plan/glb";

async function download(page: Page) {
  const [dl] = await Promise.all([page.waitForEvent("download"), page.getByRole("button", { name: "Download 3D model (.glb)" }).click()]);
  const buf = readFileSync(await dl.path());
  const json = readGlbJson(buf.buffer.slice(buf.byteOffset, buf.byteOffset + buf.byteLength) as ArrayBuffer) as {
    asset: { version: string };
    nodes: { name?: string }[];
  };
  return { name: dl.suggestedFilename(), json, nodes: json.nodes.map((n) => n.name) };
}

test("downloads the 2BHK model as .glb", async ({ page }) => {
  await page.goto("/projects/sample-2bhk/designs/1");
  await page.getByRole("tab", { name: "3D" }).click();
  await expect(page.getByTestId("house-3d").locator("canvas")).toBeVisible();
  await expect(page.getByTestId("glb-note")).toContainText("needs the live API");
  const out = await download(page);
  expect(out.name).toBe("naksha-sample-2bhk-v1-up-to-floor-0.glb");
  expect(out.json.asset.version).toBe("2.0");
  expect(out.nodes).toEqual(expect.arrayContaining(["f0_living", "f0_w_s", "f0_c4", "floor-0"]));
});

test("export includes the floors shown", async ({ page }) => {
  await page.goto("/projects/sample-villa/designs/1");
  await page.getByRole("button", { name: "Floor 1" }).click();
  await page.getByRole("tab", { name: "3D" }).click();
  await expect(page.getByTestId("house-3d").locator("canvas")).toBeVisible();
  const out = await download(page);
  expect(out.name).toBe("naksha-sample-villa-v1-up-to-floor-1.glb");
  expect(out.nodes).toEqual(expect.arrayContaining(["g1_master_bed", "g0_living"]));
});
