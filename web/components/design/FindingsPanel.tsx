"use client";

import type { Finding } from "@/lib/api/client";
import { splitFindings, vastuScore, type IndexedFinding } from "@/lib/ui/vastu";

const SEVERITY_STYLE: Record<Finding["severity"], string> = {
  blocking: "bg-red-100 text-red-800",
  warning: "bg-amber-100 text-amber-800",
  info: "bg-sky-100 text-sky-800",
};
const ORDER: Finding["severity"][] = ["blocking", "warning", "info"];

function sortBySeverity(items: IndexedFinding[]): IndexedFinding[] {
  return [...items].sort((a, b) => ORDER.indexOf(a.finding.severity) - ORDER.indexOf(b.finding.severity));
}

export function FindingsPanel({
  findings,
  active,
  onPick,
}: {
  findings: Finding[];
  active: number | null;
  onPick: (index: number | null) => void;
}) {
  if (findings.length === 0) {
    return <p className="text-sm text-stone-500">No findings for this design yet.</p>;
  }
  const { rules, vastu, uncited } = splitFindings(findings);
  const score = vastuScore(findings);

  const list = (items: IndexedFinding[]) => (
    <ul className="space-y-2">
      {sortBySeverity(items).map(({ finding: f, index: i }) => (
        <li key={i}>
          <button
            onClick={() => onPick(active === i ? null : i)}
            className={`w-full rounded-md border p-3 text-left text-sm ${active === i ? "border-red-500 bg-red-50" : "border-stone-200 bg-white hover:border-stone-400"}`}
          >
            <span className={`rounded px-1.5 py-0.5 text-xs font-semibold ${SEVERITY_STYLE[f.severity]}`}>{f.severity}</span>
            <p className="mt-1">{f.message}</p>
            {/* No citation, no finding: the source and clause are always shown. */}
            <p className="mt-1 text-xs text-stone-500">
              {f.rule_source} · {f.clause}
            </p>
          </button>
        </li>
      ))}
    </ul>
  );

  return (
    <div className="space-y-5">
      <section data-testid="rule-findings">
        <h2 className="mb-2 font-semibold">Building rules</h2>
        {rules.length > 0 ? list(rules) : <p className="text-sm text-stone-500">No building-rule findings.</p>}
      </section>

      <section data-testid="vastu-findings">
        <h2 className="mb-2 font-semibold">Vastu (advice, not a building rule)</h2>
        {score && (
          <div className="mb-3 rounded-md border border-stone-200 bg-white p-3 text-sm">
            <p data-testid="vastu-score">
              <span className="text-2xl font-semibold">{score.score}</span>/100
            </p>
            <p className="text-xs text-stone-600">
              {score.warnings} warnings, {score.infos} preferences
            </p>
            <details className="mt-1 text-xs text-stone-600">
              <summary className="cursor-pointer">How is this worked out?</summary>
              <p className="mt-1">
                Starts at 100. Each Vastu warning takes off 10 and each Vastu preference takes off 5, down to 0. Only Vastu findings
                with a cited guide section count. The weights are Naksha&apos;s, not the guide&apos;s.
              </p>
            </details>
          </div>
        )}
        {vastu.length > 0 ? list(vastu) : <p className="text-sm text-stone-500">No Vastu findings.</p>}
      </section>

      {uncited > 0 && (
        <p className="text-xs text-stone-500" data-testid="uncited-note">
          {uncited} {uncited === 1 ? "finding" : "findings"} had no citation and {uncited === 1 ? "is" : "are"} not shown.
        </p>
      )}
    </div>
  );
}
