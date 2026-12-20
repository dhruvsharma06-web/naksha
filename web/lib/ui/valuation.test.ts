import { describe, expect, it } from "vitest";
import { loadFixture } from "../plan/fixtures.test-helper";
import { formatChange, formatChangeRange, formatRange, methodText, readValuation, type Estimate } from "./valuation";

const sample = loadFixture("valuation_sample.json") as Record<string, unknown>;

describe("readValuation", () => {
  it("reads both sample projects", () => {
    for (const id of ["sample-2bhk", "sample-villa"]) {
      const v = readValuation(sample[id]);
      expect(v, id).not.toBeNull();
      expect(v!.rent.available).toBe(true);
    }
  });

  it("refuses a wrong shape instead of showing half a page", () => {
    const good = sample["sample-2bhk"] as Record<string, unknown>;
    expect(readValuation(null)).toBeNull();
    expect(readValuation({ ...good, rent: { kind: "rent", available: true } })).toBeNull();
    expect(readValuation({ ...good, sale: { kind: "sale", available: false } })).toBeNull();
    expect(readValuation({ ...good, options: [{ option: "x", label: "x", available: true }] })).toBeNull();
    const rent = good.rent as Record<string, unknown>;
    expect(readValuation({ ...good, rent: { ...rent, low_inr: 10, high_inr: 5 } })).toBeNull();
  });

  it("accepts an estimate that says why it is missing", () => {
    const good = sample["sample-2bhk"] as Record<string, unknown>;
    const v = readValuation({ ...good, rent: { kind: "rent", available: false, reason: "too few listings" } });
    expect(v?.rent).toEqual({ kind: "rent", available: false, reason: "too few listings" });
  });
});

describe("formatting", () => {
  it("formats ranges and signed changes in rupees", () => {
    expect(formatRange(36332, 45207)).toBe("₹36,332 to ₹45,207");
    expect(formatChange(7812)).toBe("+₹7,812");
    expect(formatChange(-11154)).toBe("−₹11,154");
    expect(formatChange(0.4)).toBe("₹0");
    expect(formatChangeRange(-11154, 16165)).toBe("−₹11,154 to +₹16,165");
    expect(formatChange(1234567)).toBe("+₹12,34,567");
  });

  it("names the method and the number of listings", () => {
    type Avail = Extract<Estimate, { available: true }>;
    const base = { kind: "rent" as const, available: true as const, middle_inr: 1, low_inr: 1, high_inr: 1, r2: null, notes: [] as string[] };
    const basis = { listings: 24, listing_ids: [], sources: [], localities: [], area_range_m2: [1, 2] as [number, number] };
    const reg: Avail = { ...base, method: "regression", interval: 0.8, basis };
    expect(methodText(reg)).toBe("80% range from a regression on 24 listings");
    const ppm: Avail = { ...base, method: "price_per_m2", interval: null, basis: { ...basis, listings: 5 } };
    expect(methodText(ppm)).toBe("price per m² of 5 listings (too few for a regression)");
  });
});
