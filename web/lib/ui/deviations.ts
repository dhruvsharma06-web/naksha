// Site deviations as the design page uses them (F2.3): severity table, which elements get an
// open-deviation marker, and readable text for the not-yet-agreed expected/observed shapes (CR-12).

import type { Deviation, Finding } from "../api/client";
import { indexElements } from "../plan/geometry";
import type { Plan } from "../plan/types";
import { isCited } from "./vastu";

export type DeviationSeverity = Deviation["severity"];

export const DEVIATION_SEVERITY: Readonly<Record<DeviationSeverity, { label: string; style: string; rank: number }>> = {
  stop_work: { label: "Stop work", style: "bg-red-100 text-red-800", rank: 0 },
  fix_this_week: { label: "Fix this week", style: "bg-amber-100 text-amber-800", rank: 1 },
  note: { label: "Note", style: "bg-stone-100 text-stone-700", rank: 2 },
};

const rankOf = (d: Deviation): number => DEVIATION_SEVERITY[d.severity]?.rank ?? 99;

/** Deviations with element_id === elementId, open first, then by rank; stable otherwise. */
export function deviationsFor(devs: readonly Deviation[], elementId: string): Deviation[] {
  return devs
    .map((d, i) => ({ d, i }))
    .filter(({ d }) => d.element_id === elementId)
    .sort((a, b) => {
      const open = Number(b.d.status === "open") - Number(a.d.status === "open");
      return open || rankOf(a.d) - rankOf(b.d) || a.i - b.i;
    })
    .map(({ d }) => d);
}

/** element_id -> worst (lowest rank) severity among status === "open" deviations only. */
export function openDeviationMarks(devs: readonly Deviation[]): Map<string, DeviationSeverity> {
  const marks = new Map<string, DeviationSeverity>();
  for (const d of devs) {
    if (d.status !== "open") continue;
    const prev = marks.get(d.element_id);
    if (prev === undefined || rankOf(d) < (DEVIATION_SEVERITY[prev]?.rank ?? 99)) marks.set(d.element_id, d.severity);
  }
  return marks;
}

/** Deviations whose element_id is not in indexElements(plan). */
export function unplacedDeviations(devs: readonly Deviation[], plan: Plan): Deviation[] {
  const index = indexElements(plan);
  return devs.filter((d) => !index.has(d.element_id));
}

/** Cited findings (isCited) whose element_ids include elementId, with original index. */
export function findingsFor(findings: readonly Finding[], elementId: string): { finding: Finding; index: number }[] {
  const out: { finding: Finding; index: number }[] = [];
  findings.forEach((finding, index) => {
    if (isCited(finding) && Array.isArray(finding.element_ids) && finding.element_ids.includes(elementId)) {
      out.push({ finding, index });
    }
  });
  return out;
}

const MAX_VALUE_CHARS = 120;

function format(value: unknown): string {
  if (value === null || value === undefined) return "not given";
  if (typeof value === "string") return value;
  if (typeof value === "number" || typeof value === "boolean") return String(value);
  if (Array.isArray(value)) {
    return value.map((v) => (typeof v === "object" && v !== null ? JSON.stringify(v) : format(v))).join(", ");
  }
  if (typeof value === "object") {
    return Object.entries(value as Record<string, unknown>)
      .map(([k, v]) => `${k}: ${typeof v === "object" && v !== null && !Array.isArray(v) ? JSON.stringify(v) : format(v)}`)
      .join("; ");
  }
  return String(value);
}

/** Readable text for expected/observed (CR-12 shapes). Long results are cut to 120 characters. */
export function formatDeviationValue(value: unknown): string {
  const text = format(value);
  return text.length > MAX_VALUE_CHARS ? `${text.slice(0, MAX_VALUE_CHARS - 1)}…` : text;
}
