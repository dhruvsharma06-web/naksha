// Vastu score (F3.4). A separate, optional 0-100 number worked out only from cited Vastu findings.
//
//   score = max(0, 100 - 10 x W - 5 x I)
//
// W = unique cited Vastu findings with severity warning (or blocking, which the checks never
// make, so it is weighted like a warning). I = unique cited Vastu findings with severity info.
// The weights are Naksha's own choice, not the guide's. The contract's findings list holds only
// failures, so "placements followed / placements checked" cannot be worked out here without
// copying the Python checks. The score lives only in this file: Python never works one out.
// What both sides share is the rule for spotting a Vastu finding: rule_source contains "vastu"
// in any case (agents/compliance/tests/test_vastu_source_names.py pins it).
// A finding with no rule_source or clause is never an input: no citation, no finding.

import type { Finding } from "../api/client";

export const VASTU_WEIGHTS: Readonly<Record<Finding["severity"], number>> = { blocking: 10, warning: 10, info: 5 };
export const VASTU_MAX = 100;

const nonEmpty = (v: unknown): boolean => typeof v === "string" && v.trim().length > 0;

/** true when rule_source and clause are both non-empty strings. */
export function isCited(f: Finding): boolean {
  return nonEmpty(f?.rule_source) && nonEmpty(f?.clause);
}

/** true when /vastu/i matches f.rule_source. The pytest pins this naming rule on the Python side. */
export function isVastuFinding(f: Finding): boolean {
  return typeof f?.rule_source === "string" && /vastu/i.test(f.rule_source);
}

export interface IndexedFinding {
  finding: Finding;
  /** Index into the original array. */
  index: number;
}

export interface SplitFindings {
  rules: IndexedFinding[];
  vastu: IndexedFinding[];
  uncited: number;
}

/** Cited findings split into Vastu / not Vastu, keeping input order; uncited ones are only counted. */
export function splitFindings(findings: readonly Finding[]): SplitFindings {
  const out: SplitFindings = { rules: [], vastu: [], uncited: 0 };
  findings.forEach((finding, index) => {
    if (!isCited(finding)) out.uncited += 1;
    else if (isVastuFinding(finding)) out.vastu.push({ finding, index });
    else out.rules.push({ finding, index });
  });
  return out;
}

export interface VastuScore {
  score: number;
  warnings: number;
  infos: number;
  counted: number;
}

function uniqueKey(f: Finding): string {
  const ids = Array.isArray(f.element_ids) ? [...f.element_ids].sort() : [];
  return JSON.stringify([f.rule_source, f.clause, f.severity, f.message, ids]);
}

/** null when there are no findings at all (it may mean "not checked yet"); never throws. */
export function vastuScore(findings: readonly Finding[]): VastuScore | null {
  if (findings.length === 0) return null;
  const seen = new Set<string>();
  let warnings = 0;
  let infos = 0;
  for (const f of findings) {
    if (!isCited(f) || !isVastuFinding(f)) continue;
    const key = uniqueKey(f);
    if (seen.has(key)) continue;
    seen.add(key);
    if (f.severity === "info") infos += 1;
    else warnings += 1;
  }
  const score = Math.max(0, VASTU_MAX - VASTU_WEIGHTS.warning * warnings - VASTU_WEIGHTS.info * infos);
  return { score, warnings, infos, counted: warnings + infos };
}
