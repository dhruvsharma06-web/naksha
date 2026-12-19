// Pure helpers for "Ask for a change" on the design page (POST /projects/{id}/designs/{v}/edit).

import type { JobStatus } from "../api/client";

/** The contract only says minLength 1; 4000 is the limit CR-4 proposes for `text`. */
export const CHANGE_TEXT_MAX = 4000;

export type TextCheck = { ok: true; text: string } | { ok: false; message: string };

/** Trims the request and checks it is not empty and not over the limit. */
export function checkChangeText(input: string): TextCheck {
  const text = input.trim();
  if (!text) return { ok: false, message: "Describe the change you want." };
  if (text.length > CHANGE_TEXT_MAX) {
    return { ok: false, message: `Keep it under ${CHANGE_TEXT_MAX} characters (now ${text.length}).` };
  }
  return { ok: true, text };
}

/**
 * The edit job's result is "a new design version", but the contract does not give its shape
 * (CR-20 asks for `{v}`). This accepts `{v}`, `{version}` or a bare number, and nothing else.
 */
export function newVersionFrom(result: unknown): number | null {
  const candidate =
    typeof result === "number"
      ? result
      : result && typeof result === "object"
        ? ((result as { v?: unknown }).v ?? (result as { version?: unknown }).version)
        : undefined;
  return typeof candidate === "number" && Number.isInteger(candidate) && candidate >= 1 ? candidate : null;
}

/** Words for each job status while the change is being made. */
export function jobStatusLabel(status: JobStatus["status"]): string {
  switch (status) {
    case "queued":
      return "Waiting to start";
    case "running":
      return "Making the change";
    case "done":
      return "Done";
    case "error":
      return "Failed";
  }
}
