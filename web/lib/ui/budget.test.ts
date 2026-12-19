import { describe, expect, it } from "vitest";
import { loadFixture } from "../plan/fixtures.test-helper";
import {
  budgetStorageKey,
  compareWithBudget,
  comparisonText,
  parseBudgetInput,
  quotedByStage,
  readBudget,
  serialiseBudget,
} from "./budget";
import { readQuoteResult, type QuoteCheck } from "./quotes";

const check = readQuoteResult(loadFixture<Record<string, unknown>>("quote_check_sample.json")["sample-2bhk"])!.check;

describe("quotedByStage", () => {
  it("sums the sample quote per BOQ stage", () => {
    const q = quotedByStage(check);
    const by = Object.fromEntries(q.stages.map((s) => [s.stage, [s.quotedInr, s.lines]]));
    expect(q.stages.map((s) => s.stage)).toEqual(["structure", "masonry", "doors_windows", "plastering", "flooring", "painting"]);
    expect(by).toEqual({
      structure: [264800, [1, 2, 3]],
      masonry: [247050, [4, 5]],
      doors_windows: [0, []],
      plastering: [160356, [6, 7, 8]],
      flooring: [189200, [9, 10]],
      painting: [79690, [11, 12, 13]],
    });
    expect(q.unstaged).toEqual({ quotedInr: 67250, lines: [14, 15] });
    const total = q.stages.reduce((s, x) => s + x.quotedInr, 0) + q.unstaged.quotedInr;
    expect(total).toBe(check.totals.quoted_inr);
    expect(total).toBe(1008346);
  });

  const mk = (extra: Record<string, unknown>) =>
    ({ ...check, lines: [{ line_no: 1, description: "d", unit: "cum", quantity: 2, rate_inr: 100, amount_inr: null, ...extra }] }) as unknown as QuoteCheck;

  it("bad lines are left out", () => {
    const q = quotedByStage(mk({ status: "bad_line", boq_stage: "structure" }));
    expect(q.badLines).toEqual([1]);
    expect(q.stages[0].quotedInr).toBe(0);
    expect(q.unstaged.quotedInr).toBe(0);
  });

  it("unknown stages are unstaged", () => {
    const q = quotedByStage(mk({ status: "within_range", boq_stage: "roofing" }));
    expect(q.unstaged).toEqual({ quotedInr: 200, lines: [1] });
  });
});

describe("parseBudgetInput", () => {
  it("parses Indian rupee input", () => {
    expect(parseBudgetInput("2,50,000")).toBe(250000);
    expect(parseBudgetInput("₹ 2,50,000/-")).toBe(250000);
    expect(parseBudgetInput("Rs. 1200.50")).toBe(1200.5);
    expect(parseBudgetInput("2,50,000 INR")).toBe(250000);
    expect(parseBudgetInput("1200 rs")).toBe(1200);
    expect(parseBudgetInput("")).toBeNull();
    for (const bad of ["abc", "-5", "1e5", "20000000000"]) expect(parseBudgetInput(bad), bad).toBe("invalid");
  });
});

describe("compareWithBudget", () => {
  const q = quotedByStage(check);

  it("compares with the budget", () => {
    const c = compareWithBudget(q, { structure: 250000, masonry: 250000, doors_windows: 50000, flooring: 0 });
    const by = Object.fromEntries(c.map((x) => [x.stage, x]));
    expect(by.structure).toMatchObject({ status: "over", diffInr: 14800, diffPct: 5.9 });
    expect(comparisonText(by.structure)).toBe("₹14,800 over (5.9%)");
    expect(by.masonry).toMatchObject({ status: "within", diffInr: -2950, diffPct: -1.2 });
    expect(comparisonText(by.masonry)).toBe("₹2,950 under (1.2%)");
    expect(by.doors_windows).toMatchObject({ status: "within", diffInr: -50000, diffPct: -100 });
    expect(comparisonText(by.doors_windows)).toBe("₹50,000 under (100%)");
    expect(by.flooring).toMatchObject({ status: "over", diffInr: 189200, diffPct: null });
    expect(comparisonText(by.flooring)).toBe("₹1,89,200 over");
    expect(by.painting.status).toBe("no_budget");
    expect(comparisonText(by.painting)).toBe("No budget set");
  });

  it("on budget", () => {
    const c = compareWithBudget(q, { plastering: 160356 }).find((x) => x.stage === "plastering")!;
    expect(c.status).toBe("within");
    expect(comparisonText(c)).toBe("On budget");
  });
});

describe("stored budgets", () => {
  it("reads stored budgets safely", () => {
    expect(readBudget('{"structure":250000,"roofing":5,"masonry":-1,"flooring":"x"}')).toEqual({ structure: 250000 });
    expect(readBudget("{bad")).toEqual({});
    expect(readBudget(null)).toEqual({});
  });

  it("storage key", () => {
    expect(budgetStorageKey("sample-2bhk")).toBe("naksha.budget.v1.sample-2bhk");
    expect(readBudget(serialiseBudget({ masonry: 5 }))).toEqual({ masonry: 5 });
  });
});
