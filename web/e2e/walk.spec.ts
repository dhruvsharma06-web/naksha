import { expect, test, type Page } from "@playwright/test";

async function startWalk(page: Page) {
  await page.goto("/projects/sample-2bhk/designs/1");
  await page.getByRole("tab", { name: "3D" }).click();
  await page.getByRole("button", { name: "Walk inside" }).click();
  const hud = page.getByTestId("walk-hud");
  await expect(hud).toContainText("Walking: Living");
  // the first frame writes the position
  await expect.poll(async () => hud.getAttribute("data-y")).not.toBeNull();
  return hud;
}

const readY = async (page: Page) => Number(await page.getByTestId("walk-hud").getAttribute("data-y"));

test("walk inside the 2BHK: walls stop you, exit returns", async ({ page }) => {
  const hud = await startWalk(page);
  const y0 = await readY(page);
  await page.keyboard.down("ArrowUp");
  await page.waitForTimeout(3000);
  await page.keyboard.up("ArrowUp");
  const y1 = await readY(page);
  expect(y1 - y0).toBeGreaterThan(0.3);
  expect(y1).toBeLessThan(4.75);
  await expect(hud).toContainText("Walking: Living");

  await page.getByRole("button", { name: "Exit walk" }).click();
  await expect(page.getByRole("button", { name: "Walk inside" })).toBeVisible();
  await expect(page.getByTestId("walk-hud")).toHaveCount(0);
});

test("typing in the change box does not walk", async ({ page }) => {
  await startWalk(page);
  const y0 = await readY(page);
  // The change box is disabled in sample mode, so add a plain text box to type into.
  await page.evaluate(() => {
    const box = document.createElement("textarea");
    box.setAttribute("data-testid", "typing-box");
    document.body.appendChild(box);
  });
  await page.getByTestId("typing-box").click();
  await page.keyboard.down("KeyW");
  await page.waitForTimeout(800);
  await page.keyboard.up("KeyW");
  await expect(page.getByTestId("typing-box")).toHaveValue(/^w+$/);
  expect(await readY(page)).toBe(y0);
});

test("on-screen buttons move you", async ({ page }) => {
  await startWalk(page);
  const y0 = await readY(page);
  const forward = page.getByRole("button", { name: "Move forward" });
  const box = (await forward.boundingBox())!;
  await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
  await page.mouse.down();
  await page.waitForTimeout(1500);
  await page.mouse.up();
  expect((await readY(page)) - y0).toBeGreaterThan(0.2);
});
