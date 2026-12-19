import { describe, expect, it } from "vitest";
import type { Finding } from "../api/client";
import { loadFixture } from "../plan/fixtures.test-helper";
import { isVastuFinding, splitFindings, vastuScore } from "./vastu";

const sample = loadFixture<Record<string, Finding[]>>("findings_sample.json");
const VASTU = "Complete Vastu Guide (Vastu Sastra)";
const DCPR = "DCPR 2034 (Greater Mumbai)";

function f(over: Partial<Finding> = {}): Finding {
  return { rule_source: VASTU, clause: 'Section "X", p. 1', severity: "warning", message: "m", element_ids: ["a"], ...over };
}

describe("vastuScore", () => {
  it("scores the 2BHK sample 80", () => {
    expect(vastuScore(sample["sample-2bhk"])).toEqual({ score: 80, warnings: 2, infos: 0, counted: 2 });
  });

  it("scores the villa sample 50", () => {
    expect(vastuScore(sample["sample-villa"])).toEqual({ score: 50, warnings: 4, infos: 2, counted: 6 });
  });

  it("no findings, no score", () => {
    expect(vastuScore([])).toBeNull();
  });

  it("building rules only score 100", () => {
    expect(vastuScore([f({ rule_source: DCPR, severity: "blocking" })])).toEqual({ score: 100, warnings: 0, infos: 0, counted: 0 });
  });

  it("never below zero", () => {
    const many = Array.from({ length: 11 }, (_, i) => f({ message: `m${i}` }));
    expect(vastuScore(many)?.score).toBe(0);
  });

  it("uncited findings are not inputs", () => {
    const list = [f({ clause: "" }), f({ rule_source: DCPR, severity: "blocking" })];
    expect(vastuScore(list)).toEqual({ score: 100, warnings: 0, infos: 0, counted: 0 });
    expect(splitFindings(list).uncited).toBe(1);
  });

  it("duplicates count once", () => {
    expect(vastuScore([f(), f()])).toEqual({ score: 90, warnings: 1, infos: 0, counted: 1 });
  });

  it("a Vastu blocking counts as a warning", () => {
    expect(vastuScore([f({ severity: "blocking" })])).toEqual({ score: 90, warnings: 1, infos: 0, counted: 1 });
  });

  it("Vastu is matched in any case", () => {
    expect(isVastuFinding(f({ rule_source: "complete VASTU guide" }))).toBe(true);
    expect(isVastuFinding(f({ rule_source: DCPR }))).toBe(false);
  });
});

describe("splitFindings", () => {
  it("keeps original indexes", () => {
    const s = splitFindings(sample["sample-2bhk"]);
    expect(s.rules.map((x) => x.index)).toEqual([0, 1, 2, 3, 4]);
    expect(s.vastu.map((x) => x.index)).toEqual([5, 6]);
    expect(s.uncited).toBe(0);
  });
});
