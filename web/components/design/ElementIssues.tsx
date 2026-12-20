"use client";

import type { Deviation, Finding } from "@/lib/api/client";
import { DEVIATION_SEVERITY, deviationsFor, findingsFor, formatDeviationValue } from "@/lib/ui/deviations";
import type { AsyncState } from "@/lib/ui/useAsync";

/** Findings and site deviations for the selected element. */
export function ElementIssues({
  elementId,
  findings,
  deviations,
  onPickFinding,
}: {
  elementId: string;
  findings: Finding[];
  deviations: AsyncState<Deviation[]>;
  onPickFinding: (index: number) => void;
}) {
  const own = findingsFor(findings, elementId);
  return (
    <div className="space-y-3" data-testid="element-issues">
      <div className="rounded-md border border-stone-200 bg-white p-3 text-sm" data-testid="element-findings">
        <h3 className="mb-2 font-semibold">Findings for this element</h3>
        {own.length === 0 ? (
          <p className="text-stone-500">No rule or Vastu findings for this element.</p>
        ) : (
          <ul className="space-y-2">
            {own.map(({ finding: f, index }) => (
              <li key={index}>
                <button onClick={() => onPickFinding(index)} className="w-full rounded border border-stone-200 p-2 text-left hover:border-stone-400">
                  <p>{f.message}</p>
                  <p className="mt-1 text-xs text-stone-500">
                    {f.severity} · {f.rule_source} · {f.clause}
                  </p>
                </button>
              </li>
            ))}
          </ul>
        )}
      </div>

      <div className="rounded-md border border-stone-200 bg-white p-3 text-sm" data-testid="element-deviations">
        <h3 className="mb-2 font-semibold">Site deviations</h3>
        {deviations.status === "loading" && <p className="text-stone-500">Loading site deviations…</p>}
        {deviations.status === "error" && <p className="text-red-700">Could not load site deviations: {deviations.error.message}</p>}
        {deviations.status === "ready" &&
          (() => {
            const own = deviationsFor(deviations.data, elementId);
            if (own.length === 0) return <p className="text-stone-500">No site deviations for this element.</p>;
            return (
              <ul className="space-y-2">
                {own.map((d, i) => (
                  <li key={`${d.photo_id}-${i}`} className="rounded border border-stone-200 p-2">
                    <span className={`rounded px-1.5 py-0.5 text-xs font-semibold ${DEVIATION_SEVERITY[d.severity].style}`}>
                      {DEVIATION_SEVERITY[d.severity].label}
                    </span>
                    <span className="ml-2 text-xs text-stone-500">{d.status}</span>
                    <p className="mt-1">Off by {d.offset_cm.toFixed(0)} cm</p>
                    <p className="break-words text-xs text-stone-600">Expected: {formatDeviationValue(d.expected)}</p>
                    <p className="break-words text-xs text-stone-600">Seen: {formatDeviationValue(d.observed)}</p>
                    <p className="break-all text-xs text-stone-500">Photo {d.photo_id}</p>
                  </li>
                ))}
              </ul>
            );
          })()}
      </div>
    </div>
  );
}
