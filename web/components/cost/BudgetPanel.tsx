"use client";

import { useMemo, useState } from "react";
import {
  BOQ_STAGES,
  budgetStorageKey,
  compareWithBudget,
  comparisonText,
  parseBudgetInput,
  quotedByStage,
  readBudget,
  serialiseBudget,
  type Budget,
  type BoqStage,
} from "@/lib/ui/budget";
import { formatInr, type QuoteCheck } from "@/lib/ui/quotes";

type Texts = Record<BoqStage, string>;

function safeGet(key: string): string | null {
  try {
    return typeof window === "undefined" ? null : window.localStorage.getItem(key);
  } catch {
    return null;
  }
}

function initialTexts(b: Budget): Texts {
  return Object.fromEntries(BOQ_STAGES.map((s) => [s, b[s] === undefined ? "" : b[s].toLocaleString("en-IN")])) as Texts;
}

/** Per-stage quoted amounts against a budget the owner types. Kept in this browser only. */
export function BudgetPanel({ projectId, check }: { projectId: string; check: QuoteCheck }) {
  const key = budgetStorageKey(projectId);
  // The panel mounts after the quote check has loaded in the browser, so reading storage here
  // cannot cause a hydration mismatch.
  const [texts, setTexts] = useState<Texts>(() => initialTexts(readBudget(safeGet(key))));
  const [saveError, setSaveError] = useState(false);
  const quoted = useMemo(() => quotedByStage(check), [check]);

  const parsed = BOQ_STAGES.map((s) => [s, parseBudgetInput(texts[s])] as const);
  const invalid = new Set(parsed.filter(([, v]) => v === "invalid").map(([s]) => s));
  const budget: Budget = {};
  for (const [s, v] of parsed) if (typeof v === "number") budget[s] = v;
  const rows = compareWithBudget(quoted, budget);

  function change(stage: BoqStage, text: string) {
    const next = { ...texts, [stage]: text };
    setTexts(next);
    const values = BOQ_STAGES.map((s) => [s, parseBudgetInput(next[s])] as const);
    // An invalid amount is shown as an error and nothing is saved until it is fixed.
    if (values.some(([, v]) => v === "invalid")) return;
    const toSave: Budget = {};
    for (const [s, v] of values) if (typeof v === "number") toSave[s] = v;
    try {
      window.localStorage.setItem(key, serialiseBudget(toSave));
      setSaveError(false);
    } catch {
      setSaveError(true);
    }
  }

  function clear() {
    setTexts(initialTexts({}));
    try {
      window.localStorage.removeItem(key);
      setSaveError(false);
    } catch {
      setSaveError(true);
    }
  }

  return (
    <section className="rounded-lg border border-stone-200 bg-white p-4" data-testid="budget-panel">
      <h2 className="font-semibold">Quoted against your budget</h2>
      <p className="mt-1 text-xs text-stone-600">
        Quote amounts by BOQ stage (rate × quantity). Your budget is typed by you and kept only in this browser; it is not sent
        anywhere. This is not money spent.
      </p>
      <div className="mt-3 grid gap-2 sm:grid-cols-2">
        {rows.map((r) => (
          <div key={r.stage} className="rounded-md border border-stone-200 p-3 text-sm">
            <p className="font-medium">{r.label}</p>
            <p className="text-xs text-stone-500">
              Quoted: <span data-testid={`stage-quoted-${r.stage}`} className="tabular-nums">{formatInr(r.quotedInr)}</span>
            </p>
            <label className="mt-1 block text-xs text-stone-500">
              Budget (₹, typed by you)
              <input
                data-testid={`budget-input-${r.stage}`}
                type="text"
                inputMode="numeric"
                aria-label={`Budget for ${r.label}`}
                value={texts[r.stage]}
                onChange={(e) => change(r.stage, e.target.value)}
                className="mt-0.5 w-full rounded border border-stone-300 px-2 py-1 text-sm text-stone-900"
              />
            </label>
            {invalid.has(r.stage) && (
              <p className="mt-1 text-xs text-red-700" data-testid={`budget-error-${r.stage}`}>
                Enter an amount in rupees, like 2,50,000
              </p>
            )}
            <p className="mt-1 text-xs font-medium" data-testid={`stage-status-${r.stage}`}>
              {comparisonText(r)}
            </p>
          </div>
        ))}
      </div>
      {quoted.unstaged.lines.length > 0 && (
        <p className="mt-3 text-xs text-stone-600" data-testid="unstaged-quoted">
          Not matched to a BOQ stage: {formatInr(quoted.unstaged.quotedInr)} (lines {quoted.unstaged.lines.join(", ")})
        </p>
      )}
      {saveError && (
        <p className="mt-2 text-xs text-red-700" data-testid="budget-save-error">
          Could not save in this browser.
        </p>
      )}
      <button
        type="button"
        data-testid="budget-clear"
        onClick={clear}
        className="mt-3 rounded-md border border-stone-300 bg-white px-2.5 py-1 text-sm hover:bg-stone-100"
      >
        Clear budget
      </button>
    </section>
  );
}
