// Quoted against budget (F5.6). The owner types a budget per BOQ stage; it is compared with the
// checked quote's amounts per stage. It is "quoted against budget", never "spend": nothing here
// tracks money paid. The budget is kept in this browser only (localStorage) and never sent.

import { formatInr, type QuoteCheck } from "./quotes";

/** agents/cost/boq.py STAGES. */
export const BOQ_STAGES = ["structure", "masonry", "doors_windows", "plastering", "flooring", "painting"] as const;
export type BoqStage = (typeof BOQ_STAGES)[number];

export const STAGE_LABELS: Record<BoqStage, string> = {
  structure: "Structure (RCC)",
  masonry: "Masonry",
  doors_windows: "Doors and windows",
  plastering: "Plastering",
  flooring: "Flooring",
  painting: "Painting",
};

export type Budget = Partial<Record<BoqStage, number>>;

export interface StageQuote {
  stage: BoqStage;
  quotedInr: number;
  lines: number[];
}

export interface QuotedByStage {
  stages: StageQuote[];
  unstaged: { quotedInr: number; lines: number[] };
  badLines: number[];
}

const MAX_INR = 1e10;
const paise = (x: number): number => Math.round(x * 100) / 100;
const round1 = (x: number): number => Math.round(x * 10) / 10;
const isStage = (s: unknown): s is BoqStage => typeof s === "string" && (BOQ_STAGES as readonly string[]).includes(s);

/**
 * Amount per line = rate_inr * quantity (the same rule as totals.quoted_inr), summed per
 * boq_stage and rounded to paise at the end. bad_line lines are listed apart; a null, missing or
 * unknown stage goes to "unstaged".
 */
export function quotedByStage(check: QuoteCheck): QuotedByStage {
  const sums = new Map<BoqStage, StageQuote>(BOQ_STAGES.map((stage) => [stage, { stage, quotedInr: 0, lines: [] }]));
  const unstaged = { quotedInr: 0, lines: [] as number[] };
  const badLines: number[] = [];
  for (const line of check.lines) {
    if (line.status === "bad_line") {
      badLines.push(line.line_no);
      continue;
    }
    const amount = line.rate_inr * line.quantity;
    const stage = line.boq_stage;
    if (isStage(stage)) {
      const s = sums.get(stage)!;
      s.quotedInr += amount;
      s.lines.push(line.line_no);
    } else {
      unstaged.quotedInr += amount;
      unstaged.lines.push(line.line_no);
    }
  }
  return {
    stages: [...sums.values()].map((s) => ({ ...s, quotedInr: paise(s.quotedInr) })),
    unstaged: { ...unstaged, quotedInr: paise(unstaged.quotedInr) },
    badLines,
  };
}

/** "" or whitespace -> null; strips spaces, rupee signs, "rs", "inr", "/-" and commas. Else a number or "invalid". */
export function parseBudgetInput(text: string): number | null | "invalid" {
  if (text.trim() === "") return null;
  const cleaned = text
    .toLowerCase()
    .replace(/\s+/g, "")
    .replace(/₹/g, "")
    .replace(/^(rs\.?|inr)|(rs\.?|inr)$/g, "")
    .replace(/\/-$/, "")
    .replace(/,/g, "");
  if (!/^\d+(\.\d{1,2})?$/.test(cleaned)) return "invalid";
  const value = Number(cleaned);
  return Number.isFinite(value) && value <= MAX_INR ? value : "invalid";
}

export interface StageComparison {
  stage: BoqStage;
  label: string;
  quotedInr: number;
  budgetInr: number | null;
  diffInr: number | null;
  diffPct: number | null;
  status: "over" | "within" | "no_budget";
}

export function compareWithBudget(q: QuotedByStage, budget: Budget): StageComparison[] {
  return q.stages.map((s) => {
    const budgetInr = budget[s.stage] ?? null;
    const base = { stage: s.stage, label: STAGE_LABELS[s.stage], quotedInr: s.quotedInr, budgetInr };
    if (budgetInr === null) return { ...base, diffInr: null, diffPct: null, status: "no_budget" as const };
    const diffInr = paise(s.quotedInr - budgetInr);
    return {
      ...base,
      diffInr,
      diffPct: budgetInr === 0 ? null : round1((diffInr / budgetInr) * 100),
      status: s.quotedInr > budgetInr ? ("over" as const) : ("within" as const),
    };
  });
}

/** "₹14,800 over (5.9%)" | "₹2,950 under (1.2%)" | "On budget" | "₹5,000 over" | "No budget set". */
export function comparisonText(c: StageComparison): string {
  if (c.diffInr === null) return "No budget set";
  if (c.diffInr === 0) return "On budget";
  const word = c.diffInr > 0 ? "over" : "under";
  const pct = c.diffPct === null ? "" : ` (${Math.abs(c.diffPct)}%)`;
  return `${formatInr(Math.abs(c.diffInr))} ${word}${pct}`;
}

export function budgetStorageKey(projectId: string): string {
  return `naksha.budget.v1.${projectId}`;
}

/** Tolerant: bad JSON or null -> {}; keeps only known stages with finite numbers 0..1e10. */
export function readBudget(raw: string | null): Budget {
  if (!raw) return {};
  let parsed: unknown;
  try {
    parsed = JSON.parse(raw);
  } catch {
    return {};
  }
  if (typeof parsed !== "object" || parsed === null || Array.isArray(parsed)) return {};
  const out: Budget = {};
  for (const stage of BOQ_STAGES) {
    const v = (parsed as Record<string, unknown>)[stage];
    if (typeof v === "number" && Number.isFinite(v) && v >= 0 && v <= MAX_INR) out[stage] = v;
  }
  return out;
}

export function serialiseBudget(b: Budget): string {
  return JSON.stringify(b);
}
