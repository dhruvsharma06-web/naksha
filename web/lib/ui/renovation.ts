// Renovation result (F9), as agents/renovation/agent.py returns it. The contract has no shape
// for it yet: it is proposed in docs/contract-change-requests.md (CR-24).

import type { Plan } from "../plan/types";
import { checkPlanShape } from "../plan/validate";

export interface PricedLine {
  change: number;
  room: string;
  kind: string;
  item: string;
  unit: string;
  quantity: number;
  low_inr: number;
  median_inr: number;
  high_inr: number;
  rate: { source: string; month: string; spec: string };
}

export interface Renovation {
  plan: Plan;
  valid: boolean;
  validation: { errors: { code: string; message: string }[]; warnings: { code: string; message: string }[] };
  room_names?: Record<string, string>;
  warnings: string[];
  notes: string[];
  pricing?: {
    lines: PricedLine[];
    not_priced: { room: string; kind: string; reason: string }[];
    totals: { low_inr: number; median_inr: number; high_inr: number };
    notes: string[];
  };
}

const isObj = (v: unknown): v is Record<string, unknown> => typeof v === "object" && v !== null && !Array.isArray(v);
const isNum = (v: unknown): v is number => typeof v === "number" && Number.isFinite(v);
const strings = (v: unknown): boolean => Array.isArray(v) && v.every((s) => typeof s === "string");

function lineOk(v: unknown): boolean {
  return (
    isObj(v) &&
    typeof v.item === "string" &&
    typeof v.room === "string" &&
    isNum(v.quantity) &&
    isNum(v.low_inr) &&
    isNum(v.median_inr) &&
    isNum(v.high_inr) &&
    v.low_inr <= v.high_inr &&
    isObj(v.rate) &&
    typeof v.rate.source === "string"
  );
}

function pricingOk(v: unknown): boolean {
  if (v === undefined) return true;
  if (!isObj(v) || !Array.isArray(v.lines) || !v.lines.every(lineOk)) return false;
  if (!Array.isArray(v.not_priced) || !strings(v.notes) || !isObj(v.totals)) return false;
  return isNum(v.totals.low_inr) && isNum(v.totals.median_inr) && isNum(v.totals.high_inr);
}

/** The renovation, or null when its shape is not the one above or its plan fails the schema. */
export function readRenovation(value: unknown): Renovation | null {
  if (!isObj(value) || typeof value.valid !== "boolean" || !isObj(value.validation)) return null;
  if (!checkPlanShape(value.plan).ok) return null;
  if (!Array.isArray(value.validation.errors) || !Array.isArray(value.validation.warnings)) return null;
  if (!strings(value.warnings) || !strings(value.notes) || !pricingOk(value.pricing)) return null;
  if (value.room_names !== undefined && !isObj(value.room_names)) return null;
  return value as unknown as Renovation;
}

export const CHANGE_LABEL: Record<string, string> = {
  retile_floor: "Retile the floor",
  repaint_walls: "Repaint the walls",
  replaster_walls: "Replaster the walls",
  repaint_ceiling: "Repaint the ceiling",
  new_partition: "New partition wall",
  new_window: "New window",
  new_door: "New door",
  remove_wall: "Remove a wall",
  kitchen_platform: "Kitchen platform",
};

/** The owner's name for a room, else its id. */
export function roomName(r: Renovation, id: string): string {
  return r.room_names?.[id] ?? id;
}
