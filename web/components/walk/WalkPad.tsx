"use client";

import type { WalkButtons } from "@/lib/plan/walk";

const BUTTONS: { key: keyof WalkButtons; label: string; glyph: string; cell: string }[] = [
  { key: "forward", label: "Move forward", glyph: "▲", cell: "col-start-2 row-start-1" },
  { key: "left", label: "Turn left", glyph: "◀", cell: "col-start-1 row-start-2" },
  { key: "back", label: "Move back", glyph: "▼", cell: "col-start-2 row-start-2" },
  { key: "right", label: "Turn right", glyph: "▶", cell: "col-start-3 row-start-2" },
];

/** On-screen walk buttons for phones. A button is held while the pointer is down on it. */
export function WalkPad({ onChange }: { onChange: (b: keyof WalkButtons, pressed: boolean) => void }) {
  return (
    <div className="grid grid-cols-3 gap-1" data-testid="walk-pad">
      {BUTTONS.map((b) => (
        <button
          key={b.key}
          type="button"
          aria-label={b.label}
          className={`${b.cell} h-11 w-11 touch-none select-none rounded-md border border-stone-300 bg-white/90 text-stone-800 shadow-sm active:bg-amber-200`}
          onPointerDown={(e) => {
            e.currentTarget.setPointerCapture(e.pointerId);
            onChange(b.key, true);
          }}
          onPointerUp={() => onChange(b.key, false)}
          onPointerCancel={() => onChange(b.key, false)}
          onLostPointerCapture={() => onChange(b.key, false)}
          onContextMenu={(e) => e.preventDefault()}
        >
          {b.glyph}
        </button>
      ))}
    </div>
  );
}
