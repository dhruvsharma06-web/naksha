"use client";

import { useId } from "react";
import { FilePick } from "@/components/studio/FilePick";
import { WAITS_ON } from "@/lib/ui/studio";

/**
 * Pick a photo or PDF of an existing floor plan and preview it. Turning it into plan_json is
 * CR-17 (docs/contract-change-requests.md); until then the drawing is a reference to trace by hand.
 */
export function PlanImportPanel() {
  const waitsId = useId();
  return (
    <div className="rounded-lg border border-stone-200 bg-white p-3 text-sm" data-testid="plan-import">
      <p className="mb-2 font-medium">Import from a drawing</p>
      <FilePick purpose="plan_image" label="Photo or PDF of a floor plan" testId="plan-file" />
      <button
        type="button"
        disabled
        aria-describedby={waitsId}
        className="mt-3 w-full rounded-md bg-amber-700 px-3 py-1.5 text-sm font-medium text-white disabled:cursor-not-allowed disabled:opacity-50"
      >
        Convert to plan
      </button>
      <p id={waitsId} className="mt-1 text-xs text-stone-500" data-testid="waits-plan_import">
        {WAITS_ON.plan_import} Until then, trace the drawing with Add a room. A converted plan will open here as a draft
        for you to check before saving.
      </p>
    </div>
  );
}
