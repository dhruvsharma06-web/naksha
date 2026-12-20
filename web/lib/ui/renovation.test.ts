import { describe, expect, it } from "vitest";
import { loadFixture } from "../plan/fixtures.test-helper";
import { readRenovation, roomName } from "./renovation";

const sample = loadFixture("renovation_sample.json") as Record<string, unknown>;
const good = sample["sample-2bhk"] as Record<string, unknown>;

describe("readRenovation", () => {
  it("reads the sample", () => {
    const r = readRenovation(good);
    expect(r).not.toBeNull();
    expect(r!.valid).toBe(true);
    expect(r!.pricing!.lines.length).toBeGreaterThan(0);
    expect(roomName(r!, "f0_living_room")).toBe("Living room");
    expect(roomName(r!, "f0_unknown")).toBe("f0_unknown");
  });

  it("refuses a wrong shape or a plan that fails the schema", () => {
    expect(readRenovation(null)).toBeNull();
    expect(readRenovation({ ...good, valid: "yes" })).toBeNull();
    expect(readRenovation({ ...good, plan: { units: "ft", floors: [] } })).toBeNull();
    const pricing = good.pricing as Record<string, unknown>;
    expect(readRenovation({ ...good, pricing: { ...pricing, totals: {} } })).toBeNull();
    const line = (pricing.lines as Record<string, unknown>[])[0];
    expect(readRenovation({ ...good, pricing: { ...pricing, lines: [{ ...line, low_inr: 9e9 }] } })).toBeNull();
  });

  it("accepts a result without pricing", () => {
    const rest = { ...good };
    delete rest.pricing;
    expect(readRenovation(rest)?.pricing).toBeUndefined();
  });
});
