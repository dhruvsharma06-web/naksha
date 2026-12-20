import { describe, expect, it } from "vitest";
import { checkPlanShape } from "./validate";
import { loadFixture } from "./fixtures.test-helper";

describe("checkPlanShape (contracts/plan.schema.json)", () => {
  it("accepts both fixtures", () => {
    expect(checkPlanShape(loadFixture("plan_2bhk.json")).ok).toBe(true);
    expect(checkPlanShape(loadFixture("plan_g1_villa.json")).ok).toBe(true);
  });

  it("rejects wrong units, unknown keys and bad opening types with paths", () => {
    const plan = loadFixture<Record<string, unknown>>("plan_2bhk.json");
    const bad = structuredClone(plan) as { units: string; floors: { openings: { type: string }[] }[]; extra?: number };
    bad.units = "ft";
    bad.extra = 1;
    bad.floors[0].openings[0].type = "arch";
    const res = checkPlanShape(bad);
    expect(res.ok).toBe(false);
    if (!res.ok) {
      const paths = res.issues.map((i) => i.path);
      expect(paths).toContain("/units");
      expect(paths).toContain("/floors/0/openings/0/type");
      expect(res.issues.some((i) => i.message.includes("additional"))).toBe(true);
    }
  });

  it("rejects non-objects", () => {
    expect(checkPlanShape(null).ok).toBe(false);
    expect(checkPlanShape("plan").ok).toBe(false);
  });
});
