import { describe, expect, it } from "vitest";
import { loadFixture } from "../plan/fixtures.test-helper";
import { formatInr, formatRate, lineNotes, lineStatusLabel, readQuoteResult, type CheckedLine } from "./quotes";

const sample = loadFixture<Record<string, unknown>>("quote_check_sample.json")["sample-2bhk"];

describe("readQuoteResult", () => {
  it("accepts the cost agent's real output on the sample quote", () => {
    const r = readQuoteResult(sample);
    expect(r).not.toBeNull();
    expect(r!.check.lines.filter((l) => l.status === "above_range").map((l) => l.line_no)).toEqual([2, 5, 11]);
    expect(r!.negotiation!.requires_owner_approval).toBe(true);
  });

  it("refuses shapes the page cannot show", () => {
    expect(readQuoteResult(null)).toBeNull();
    expect(readQuoteResult({ check: { lines: [], totals: {}, notes: "x" } })).toBeNull();
    const line = { line_no: 1, description: "d", status: "too_dear" };
    expect(readQuoteResult({ check: { lines: [line], totals: {}, notes: [] } })).toBeNull();
    const flaggedWithoutGap = { line_no: 1, description: "d", status: "above_range", benchmark: {} };
    expect(readQuoteResult({ check: { lines: [flaggedWithoutGap], totals: {}, notes: [] } })).toBeNull();
    const sentDraft = { draft_message: "m", lines: [], status: "sent" };
    expect(readQuoteResult({ check: { lines: [], totals: {}, notes: [] }, negotiation: sentDraft })).toBeNull();
  });

  it("allows no negotiation", () => {
    expect(readQuoteResult({ check: { lines: [], totals: {}, notes: [] }, negotiation: null })).not.toBeNull();
  });
});

describe("money", () => {
  it("uses Indian digit grouping", () => {
    expect(formatInr(1234567.4)).toBe("₹12,34,567");
    expect(formatInr(0)).toBe("₹0");
    expect(formatRate(28)).toBe("₹28");
    expect(formatRate(2.6)).toBe("₹2.60");
    expect(formatRate(13558.5)).toBe("₹13,559");
  });
});

describe("line notes", () => {
  const base: CheckedLine = {
    line_no: 1,
    description: "d",
    unit: "sqm",
    quantity: 104,
    rate_inr: 1750,
    amount_inr: 100,
    boq_item: "Flooring, other rooms",
    status: "within_range",
    reason: "",
    benchmark: null,
    quantity_check: { boq_quantity: 86.59, boq_unit: "m2", quoted_in_boq_unit: 104, diff_pct: 20.1, status: "over" },
    arithmetic_ok: false,
  };

  it("names quantity and arithmetic problems", () => {
    expect(lineNotes(base)).toEqual([
      "Quantity is 20.1% more than the BOQ (86.59 m2).",
      "Amount ₹100 is not rate × quantity (₹1,82,000).",
    ]);
  });

  it("says why a line was not checked", () => {
    const notes = lineNotes({ ...base, status: "no_benchmark", reason: "doors have no rate", quantity_check: null, arithmetic_ok: true });
    expect(notes).toEqual(["Doors have no rate."]);
    expect(lineStatusLabel("not_in_boq")).toBe("Not in BOQ");
  });
});

describe("boq_stage", () => {
  const wrap = (extra: Record<string, unknown>) => ({
    check: { lines: [{ line_no: 1, description: "d", status: "no_match", ...extra }], totals: {}, notes: [] },
  });

  it("checks the type of boq_stage", () => {
    expect(readQuoteResult(wrap({ boq_stage: 5 }))).toBeNull();
    expect(readQuoteResult(wrap({ boq_stage: null }))).not.toBeNull();
    expect(readQuoteResult(wrap({}))).not.toBeNull();
    expect(readQuoteResult(wrap({ boq_stage: "structure" }))).not.toBeNull();
  });

  it("sample lines carry their stage", () => {
    const lines = readQuoteResult(sample)!.check.lines;
    expect(lines.find((l) => l.line_no === 1)!.boq_stage).toBe("structure");
    expect(lines.find((l) => l.line_no === 14)!.boq_stage).toBeNull();
  });
});
