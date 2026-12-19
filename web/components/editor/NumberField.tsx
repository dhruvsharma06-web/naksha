"use client";

import { useState } from "react";

/**
 * Number input that keeps what the user types and only commits on blur or Enter, so snapping
 * to 5 cm does not fight the keyboard. Blank or invalid text is rejected and the last value comes
 * back. It is a text input so a decimal comma ("3,5") reaches the parser.
 */
export function NumberField({
  label,
  value,
  onCommit,
  min,
  suffix = "m",
  testId,
}: {
  label: string;
  value: number;
  onCommit: (v: number) => void;
  min?: number;
  suffix?: string;
  testId?: string;
}) {
  const [draft, setDraft] = useState<string | null>(null);
  const commit = () => {
    if (draft === null) return;
    // a blank field means "never mind": Number("") is 0, which would move or resize the element
    const text = draft.trim().replace(",", ".");
    const v = Number(text);
    if (text !== "" && Number.isFinite(v) && (min === undefined || v >= min)) onCommit(v);
    setDraft(null);
  };
  return (
    <label className="block text-xs text-stone-500">
      {label}
      <span className="mt-0.5 flex items-center gap-1">
        <input
          data-testid={testId}
          type="text"
          inputMode="decimal"
          className="w-full rounded border border-stone-300 bg-white px-2 py-1 text-sm text-stone-900"
          value={draft ?? String(value)}
          onChange={(e) => setDraft(e.target.value)}
          onBlur={commit}
          onKeyDown={(e) => {
            if (e.key === "Enter") commit();
            if (e.key === "Escape") setDraft(null);
          }}
        />
        <span className="text-stone-500">{suffix}</span>
      </span>
    </label>
  );
}
