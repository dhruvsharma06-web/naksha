// Browser-side shape check of plan_json against contracts/plan.schema.json.
// This is a fast first gate for the editor and for imported files. The full geometric
// validation (overlaps, reachability, openings) is the Python validator on the server
// (agents/common/plan_validator.py); this file does not try to repeat it.

import Ajv2020 from "ajv/dist/2020";
import schema from "../generated/plan.schema.json";
import type { Plan } from "./types";

const ajv = new Ajv2020({ allErrors: true, strict: false });
const check = ajv.compile<Plan>(schema);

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
