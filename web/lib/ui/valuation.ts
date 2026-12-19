// Rent and resale ranges (F8), as agents/valuation/agent.py returns them. The contract has no
// shape for these yet: it is proposed in docs/contract-change-requests.md (CR-23).

import { formatInr } from "./quotes";

export interface Basis {
  listings: number;
  listing_ids: string[];
  sources: string[];
  localities: string[];
  area_range_m2: [number, number];
}

export type Estimate =
  | {
      kind: "rent" | "sale";
      available: true;
      method: "regression" | "price_per_m2";
      interval: number | null;
      middle_inr: number;
      low_inr: number;
      high_inr: number;
      r2: number | null;
      basis: Basis;
      notes: string[];
    }
  | { kind: "rent" | "sale"; available: false; reason: string };

export type OptionImpact =
  | {
      option: string;
      label: string;
      kind: "rent" | "sale";
      available: true;
      method: string;
      assumption: string;
      middle_inr: number;
      low_inr: number;
      high_inr: number;
    }
  | { option: string; label: string; kind: "rent" | "sale"; available: false; reason: string };

export interface Valuation {
  design: { carpet_area_m2: number; bedrooms: number; bathrooms: number; floors: number };
  locality: string | null;
  rent: Estimate;
  sale: Estimate;
  options: OptionImpact[];
  rejected_listings: { index: number; id: string | null; reason: string }[];
  notes: string[];
}

const isObj = (v: unknown): v is Record<string, unknown> => typeof v === "object" && v !== null && !Array.isArray(v);
const isNum = (v: unknown): v is number => typeof v === "number" && Number.isFinite(v);

function rangeOk(v: Record<string, unknown>): boolean {
  return isNum(v.middle_inr) && isNum(v.low_inr) && isNum(v.high_inr) && v.low_inr <= v.high_inr;
}

function estimateOk(v: unknown): boolean {
  if (!isObj(v) || (v.kind !== "rent" && v.kind !== "sale")) return false;
  if (v.available === false) return typeof v.reason === "string";
  if (v.available !== true || !rangeOk(v) || !Array.isArray(v.notes)) return false;
  const b = v.basis;
  return isObj(b) && isNum(b.listings) && Array.isArray(b.sources) && Array.isArray(b.localities);
}

function optionOk(v: unknown): boolean {
  if (!isObj(v) || typeof v.option !== "string" || typeof v.label !== "string") return false;
  if (v.available === false) return typeof v.reason === "string";
  return v.available === true && rangeOk(v) && typeof v.assumption === "string";
}

/** The valuation, or null when its shape is not the one above (the page then shows an error). */
export function readValuation(value: unknown): Valuation | null {
  if (!isObj(value) || !isObj(value.design)) return null;
  if (!estimateOk(value.rent) || !estimateOk(value.sale)) return null;
  if (!Array.isArray(value.options) || !value.options.every(optionOk)) return null;
  if (!Array.isArray(value.rejected_listings) || !Array.isArray(value.notes)) return null;
  return value as unknown as Valuation;
}

/** "₹36,332 to ₹45,207". */
export function formatRange(low: number, high: number): string {
  return `${formatInr(low)} to ${formatInr(high)}`;
}

/** A signed change: "+₹7,812", "−₹1,200", "₹0". */
export function formatChange(value: number): string {
  const r = Math.round(value);
  if (r === 0) return formatInr(0);
  return `${r > 0 ? "+" : "−"}${formatInr(Math.abs(r))}`;
}

/** "+₹4,944 to +₹10,860" for an option's range. */
export function formatChangeRange(low: number, high: number): string {
  return `${formatChange(low)} to ${formatChange(high)}`;
}

export function methodText(e: Extract<Estimate, { available: true }>): string {
  if (e.method === "regression") {
    const pct = Math.round((e.interval ?? 0.8) * 100);
    return `${pct}% range from a regression on ${e.basis.listings} listings`;
  }
  return `price per m² of ${e.basis.listings} listings (too few for a regression)`;
}

export const KIND_LABEL: Record<"rent" | "sale", string> = { rent: "Monthly rent", sale: "Resale value" };
