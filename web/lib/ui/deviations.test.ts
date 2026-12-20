import { describe, expect, it } from "vitest";
import type { Deviation, Finding } from "../api/client";
import { loadFixture } from "../plan/fixtures.test-helper";
import type { Plan } from "../plan/types";
import { deviationsFor, findingsFor, formatDeviationValue, openDeviationMarks, unplacedDeviations } from "./deviations";

const sample = loadFixture<Record<string, Deviation[]>>("deviation_sample.json");
const twoBhk = loadFixture<Plan>("plan_2bhk.json");

function dev(over: Partial<Deviation> = {}): Deviation {
  return { photo_id: "p", element_id: "x", expected: null, observed: null, offset_cm: 1, severity: "note", status: "open", ...over };
}

describe("deviation marks", () => {
  it("marks only open deviations, 2BHK", () => {
    expect(openDeviationMarks(sample["sample-2bhk"])).toEqual(
      new Map([
        ["f0_c4", "stop_work"],
        ["f0_d_toilet", "fix_this_week"],
      ]),
    );
  });

  it("worst open severity wins", () => {
    const marks = openDeviationMarks([dev({ severity: "note" }), dev({ severity: "stop_work" })]);
    expect(marks).toEqual(new Map([["x", "stop_work"]]));
  });

  it("fixed deviations are not marked, villa", () => {
    expect(openDeviationMarks(sample["sample-villa"])).toEqual(new Map([["g1_win_master", "fix_this_week"]]));
  });
});

describe("deviationsFor", () => {
  it("puts open first, then rank", () => {
    const a = dev({ severity: "note", status: "open" });
    const b = dev({ severity: "stop_work", status: "fixed" });
    const c = dev({ severity: "fix_this_week", status: "open" });
    expect(deviationsFor([a, b, c, dev({ element_id: "other" })], "x")).toEqual([c, a, b]);
  });
});

it("finds deviations for elements not in the plan", () => {
  const missing = dev({ element_id: "zz_missing" });
  expect(unplacedDeviations([...sample["sample-2bhk"], missing], twoBhk)).toEqual([missing]);
});

describe("formatDeviationValue", () => {
  it("formats expected and observed values", () => {
    expect(formatDeviationValue({ at_m: [5, 5.12] })).toBe("at_m: 5, 5.12");
    expect(formatDeviationValue({ wall: "f0_w_passage_rear", offset_m: 4.55 })).toBe("wall: f0_w_passage_rear; offset_m: 4.55");
    expect(formatDeviationValue(null)).toBe("not given");
    expect(formatDeviationValue(undefined)).toBe("not given");
    expect(formatDeviationValue("x")).toBe("x");
    expect(formatDeviationValue(12)).toBe("12");
    expect(formatDeviationValue({ a: { b: 1 } })).toBe('a: {"b":1}');
  });

  it("cuts long values to 120 characters", () => {
    const out = formatDeviationValue("a".repeat(200));
    expect(out).toBe("a".repeat(119) + "…");
    expect(out).toHaveLength(120);
  });
});

it("findingsFor skips uncited findings", () => {
  const cited: Finding = { rule_source: "S", clause: "C", severity: "info", message: "m", element_ids: ["x"] };
  const uncited: Finding = { rule_source: "S", clause: "", severity: "info", message: "m2", element_ids: ["x"] };
  expect(findingsFor([uncited, cited], "x")).toEqual([{ finding: cited, index: 1 }]);
});

describe("openDeviationMarks with an unknown severity", () => {
  it("does not throw and keeps a known severity", () => {
    const base = { element_id: "w1", status: "open" } as const;
    const devs = [
      { ...base, id: "d1", severity: "critical" },
      { ...base, id: "d2", severity: "note" },
    ] as unknown as Parameters<typeof openDeviationMarks>[0];
    expect(() => openDeviationMarks(devs)).not.toThrow();
    expect(openDeviationMarks(devs).get("w1")).toBe("note");
  });
});
