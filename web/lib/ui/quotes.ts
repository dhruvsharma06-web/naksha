// Quote check result and counter-offer draft, as the cost agent returns them
// (agents/cost/quotes.py and negotiation.py). The contract does not define these shapes yet:
// they are proposed in docs/contract-change-requests.md CR-21, so they live here, not in the
// generated API types.

export type LineStatus =
  | "above_range"
  | "within_range"
  | "below_range"
  | "no_match"
  | "no_benchmark"
  | "not_in_boq"
  | "unit_mismatch"
  | "bad_line";

export interface Benchmark {
  unit: string;
  low_inr: number;
  median_inr: number;
  high_inr: number;
  month: string;
  source: string;
  source_url?: string;
  spec?: string;
  rate_in_benchmark_unit: number;
  median_in_quote_unit: number;
}

export interface QuantityCheck {
  boq_quantity: number;
  boq_unit: string;
  quoted_in_boq_unit: number;
  diff_pct: number;
  status: "ok" | "over" | "under";
}

export interface CheckedLine {
  line_no: number;
  description: string;
  unit: string;
  quantity: number;
  rate_inr: number;
  amount_inr: number | null;
  boq_item: string | null;
  /** Stage of the matched BOQ item; null when the line has no BOQ item or it is not in this BOQ. */
  boq_stage?: string | null;
  status: LineStatus;
  reason: string;
  benchmark: Benchmark | null;
  quantity_check: QuantityCheck | null;
  arithmetic_ok: boolean | null;
  gap_inr_per_unit?: number;
  gap_inr?: number;
  gap_pct?: number;
  over_median_inr?: number;
}

export interface QuoteCheck {
  quote_id: string | null;
  vendor: string | null;
  city: string;
  lines: CheckedLine[];
  totals: {
    quoted_inr: number;
    lines: number;
    above_range: number;
    gap_inr: number;
    over_median_inr: number;
    not_checked: number;
    quantity_off: number;
    arithmetic_errors: number;
  };
  notes: string[];
}

export interface CounterOffer {
  /** Set by the API once the draft is stored; needed to approve it. Absent in samples. */
  negotiation_id?: string;
  quote_id: string | null;
  status: "awaiting_approval";
  requires_owner_approval: true;
  lines: {
    line_no: number;
    description: string;
    unit: string;
    quantity: number;
    quoted_rate_inr: number;
    proposed_rate_inr: number;
    saving_inr: number;
    source: string;
  }[];
  saving_inr: number;
  draft_message: string;
}

export interface QuoteResult {
  check: QuoteCheck;
  negotiation: CounterOffer | null;
}

const STATUSES: readonly LineStatus[] = [
  "above_range",
  "within_range",
  "below_range",
  "no_match",
  "no_benchmark",
  "not_in_boq",
  "unit_mismatch",
  "bad_line",
];

const isObj = (v: unknown): v is Record<string, unknown> => typeof v === "object" && v !== null && !Array.isArray(v);
const isNum = (v: unknown): v is number => typeof v === "number" && Number.isFinite(v);

/**
 * Reads a quote check result (a job result or a sample file entry). Returns null when the shape
 * is not the one above, so the page shows an error instead of a half-filled table.
 */
export function readQuoteResult(value: unknown): QuoteResult | null {
  if (!isObj(value) || !isObj(value.check)) return null;
  const check = value.check;
  if (!Array.isArray(check.lines) || !isObj(check.totals) || !Array.isArray(check.notes)) return null;
  for (const line of check.lines) {
    if (!isObj(line)) return null;
    if (!isNum(line.line_no) || typeof line.description !== "string") return null;
    if (typeof line.status !== "string" || !STATUSES.includes(line.status as LineStatus)) return null;
    if (line.boq_stage !== undefined && line.boq_stage !== null && typeof line.boq_stage !== "string") return null;
    if (line.status === "above_range" && !(isNum(line.gap_inr) && isNum(line.gap_pct) && isObj(line.benchmark))) return null;
  }
  const neg = value.negotiation;
  if (neg !== null && neg !== undefined) {
    if (!isObj(neg) || typeof neg.draft_message !== "string" || !Array.isArray(neg.lines)) return null;
    if (neg.status !== "awaiting_approval") return null;
  }
  return value as unknown as QuoteResult;
}

/** Rupees with Indian digit grouping, no decimals: 1234567 -> "₹12,34,567". */
export function formatInr(value: number): string {
  return `₹${Math.round(value).toLocaleString("en-IN")}`;
}

/** Rupees per unit, keeping paise when they matter: 28 -> "₹28", 13558.5 -> "₹13,558.50". */
export function formatRate(value: number): string {
  const whole = Number.isInteger(value) || value >= 1000;
  return `₹${value.toLocaleString("en-IN", whole ? { maximumFractionDigits: 0 } : { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
}

const LABELS: Record<LineStatus, string> = {
  above_range: "Above range",
  within_range: "Within range",
  below_range: "Below range",
  no_match: "Not matched",
  no_benchmark: "No benchmark",
  not_in_boq: "Not in BOQ",
  unit_mismatch: "Unit not comparable",
  bad_line: "Missing rate or quantity",
};

export function lineStatusLabel(status: LineStatus): string {
  return LABELS[status];
}

/** Notes for one line beyond its status: quantity off the BOQ, arithmetic, why it was not checked. */
export function lineNotes(line: CheckedLine): string[] {
  const notes: string[] = [];
  const q = line.quantity_check;
  if (q && q.status !== "ok") {
    const dir = q.status === "over" ? "more" : "less";
    notes.push(`Quantity is ${Math.abs(q.diff_pct)}% ${dir} than the BOQ (${q.boq_quantity} ${q.boq_unit}).`);
  }
  if (line.arithmetic_ok === false && line.amount_inr !== null) {
    notes.push(`Amount ${formatInr(line.amount_inr)} is not rate × quantity (${formatInr(line.rate_inr * line.quantity)}).`);
  }
  if (line.reason && line.status !== "above_range") notes.push(capitalise(line.reason) + ".");
  return notes;
}

function capitalise(s: string): string {
  return s.charAt(0).toUpperCase() + s.slice(1);
}
