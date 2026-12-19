// Browser-side shape check of plan_json against contracts/plan.schema.json.
// This is a fast first gate for the editor and for imported files. The full geometric
// validation (overlaps, reachability, openings) is the Python validator on the server
// (agents/common/plan_validator.py); this file does not try to repeat it.

// The validator is precompiled by scripts/sync-contracts.mjs (ajv standalone), because the page
// Content-Security-Policy does not allow eval and ajv.compile would use new Function.
import validatePlan from "../generated/plan-validator.js";
import type { Plan } from "./types";

type ErrorObject = { instancePath?: string; message?: string };
type PlanCheck = ((value: unknown) => value is Plan) & { errors?: ErrorObject[] | null };
const check = validatePlan as unknown as PlanCheck;

export interface SchemaIssue {
  path: string;
  message: string;
}

export function checkPlanShape(value: unknown): { ok: true; plan: Plan } | { ok: false; issues: SchemaIssue[] } {
  if (check(value)) return { ok: true, plan: value };
  const issues = (check.errors ?? []).map((e) => ({
    path: e.instancePath || "<root>",
    message: e.message ?? "invalid",
  }));
  return { ok: false, issues };
}
