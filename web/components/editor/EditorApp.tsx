"use client";

// Local plan editor: rooms with exact measurements, walls generated from the rooms, doors and
// windows on walls, open-plan edges, several floors. Works fully in the browser and keeps the
// draft in localStorage. Saving to a project waits for the API (CR-19); until then the plan is
// exported and imported as plan_json files.

import { useMemo, useState } from "react";
import { NumberField } from "./NumberField";
import { PlanImportPanel } from "./PlanImportPanel";
import { PlanView2D } from "@/components/PlanView2D";
import {
  addFloor,
  addOpening,
  addRoom,
  blankDoc,
  EXTERIOR_WALL_M,
  fromPlan,
  INTERIOR_WALL_M,
  removeOpening,
  removeRoom,
  removeTopFloor,
  ROOM_TYPES,
  roomsBesideWall,
  setOpen,
  toPlan,
  updateOpening,
  updateRoom,
  type EditorDoc,
} from "@/lib/plan/editor";
import { floorStats, snap, wallDirection, wallLength } from "@/lib/plan/geometry";
import { checkPlanShape } from "@/lib/plan/validate";
import { roomLabel } from "@/lib/ui/rooms";

const STORAGE_KEY = "naksha.editor.v1";
const MAX_IMPORT_BYTES = 2_000_000;

function isFloor(f: unknown): f is EditorDoc["floors"][number] {
  const x = f as Record<string, unknown>;
  return !!x && typeof x.level === "number" && Array.isArray(x.rooms) && Array.isArray(x.openings);
}

function loadDraft(): EditorDoc {
  try {
    const raw = window.localStorage.getItem(STORAGE_KEY);
    if (raw) {
      const doc = JSON.parse(raw) as EditorDoc;
      if (Array.isArray(doc.floors) && doc.floors.length && doc.floors.every(isFloor)) {
        // drafts saved before open plan existed have no `open` list
        return { ...doc, floors: doc.floors.map((f) => ({ ...f, open: Array.isArray(f.open) ? f.open : [] })) };
      }
    }
  } catch {
    // a broken draft is ignored; the user starts blank
  }
  return blankDoc();
}

/** Keeps the draft in this browser. False when the browser refuses (storage full or blocked). */
function saveDraft(doc: EditorDoc): boolean {
  try {
    window.localStorage.setItem(STORAGE_KEY, JSON.stringify(doc));
    return true;
  } catch {
    return false;
  }
}

function download(name: string, text: string) {
  const url = URL.createObjectURL(new Blob([text], { type: "application/json" }));
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  // some browsers only download from an anchor in the document, and need the URL until the
  // download has started
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

const btn = "rounded-md border border-stone-300 bg-white px-2.5 py-1 text-sm hover:bg-stone-100 disabled:opacity-50";
const btnPrimary = "rounded-md bg-amber-700 px-2.5 py-1 text-sm font-medium text-white hover:bg-amber-800";
const btnDanger = "rounded-md border border-red-300 bg-white px-2.5 py-1 text-sm text-red-700 hover:bg-red-50";

export default function EditorApp() {
  const [doc, setDoc] = useState<EditorDoc>(loadDraft);
  const [level, setLevel] = useState(0);
  const [selected, setSelected] = useState<string | null>(null);
  const [message, setMessage] = useState<{ kind: "ok" | "error"; text: string } | null>(null);
  const [newRoom, setNewRoom] = useState({ type: "bedroom", w: 3.6, d: 3.6 });
  const [draftSaved, setDraftSaved] = useState(true);

  // every change is saved as it happens; a refused write shows a note and the editor keeps working
  const commitDoc = (next: EditorDoc) => {
    setDoc(next);
    setDraftSaved(saveDraft(next));
  };

  const { plan, issues } = useMemo(() => toPlan(doc), [doc]);
  const shape = useMemo(() => checkPlanShape(plan), [plan]);
  const floorDoc = doc.floors.find((f) => f.level === level) ?? doc.floors[0];
  const floor = plan.floors.find((f) => f.level === floorDoc.level)!;
  const stats = floorStats(floor);
  const highlight = useMemo(() => new Set(issues.filter((i) => i.level === floorDoc.level).flatMap((i) => i.ids)), [issues, floorDoc.level]);

  const room = floorDoc.rooms.find((r) => r.id === selected);
  const wall = floor.walls.find((w) => w.id === selected);
  const opening = floorDoc.openings.find((o) => o.id === selected);
  const planOpening = floor.openings.find((o) => o.id === selected);
  const beside = wall ? roomsBesideWall(floorDoc, wall) : [];
  // Export only a plan the editor is happy with: otherwise openings would be silently left out.
  const canExport = shape.ok && issues.length === 0 && plan.floors.some((f) => f.rooms.length > 0);

  const change = (next: EditorDoc) => {
    commitDoc(next);
    setMessage(null);
  };

  function addRoomHere() {
    // place the new room to the right of everything on this floor
    const right = floorDoc.rooms.reduce((m, r) => Math.max(m, r.x + r.w), 0);
    change(addRoom(doc, floorDoc.level, { type: newRoom.type, x: right, y: 0, w: newRoom.w, d: newRoom.d }));
  }

  const hasWork = doc.floors.some((f) => f.rooms.length > 0);
  const okToReplace = () => !hasWork || window.confirm("Replace the current plan? Your draft will be lost unless you export it first.");

  function load(next: EditorDoc, text: string) {
    commitDoc(next);
    setLevel(0);
    setSelected(null);
    setMessage({ kind: "ok", text });
  }

  async function loadSample(file: string) {
    try {
      const res = await fetch(`/sample/${file}`);
      if (!res.ok) throw new Error(`could not load ${file}`);
      const r = fromPlan(await res.json());
      if (r.ok) load({ ...r.doc, source: file }, `Loaded sample ${file}. Walls are regenerated from the rooms; columns are not kept.`);
      else setMessage({ kind: "error", text: r.reason });
    } catch (e) {
      setMessage({ kind: "error", text: String(e) });
    }
  }

  async function importFile(file: File) {
    if (file.size > MAX_IMPORT_BYTES) {
      setMessage({ kind: "error", text: "That file is larger than 2 MB; a plan_json is much smaller." });
      return;
    }
    try {
      const data: unknown = JSON.parse(await file.text());
      const check = checkPlanShape(data);
      if (!check.ok) {
        setMessage({ kind: "error", text: `Not a valid plan_json: ${check.issues.slice(0, 3).map((i) => `${i.path} ${i.message}`).join("; ")}` });
        return;
      }
      const r = fromPlan(check.plan);
      // the editor regenerates walls at 230/115 mm and has no columns yet: say what is lost
      const lost = check.plan.floors.some(
        (f) => f.columns.length > 0 || f.walls.some((w) => w.thickness !== EXTERIOR_WALL_M && w.thickness !== INTERIOR_WALL_M),
      );
      const note = lost ? " Walls are regenerated from the rooms at 230/115 mm; columns and other wall thicknesses are not kept." : "";
      if (r.ok) load(r.doc, `Imported ${file.name}.${note}`);
      else setMessage({ kind: "error", text: r.reason });
    } catch {
      setMessage({ kind: "error", text: "That file is not JSON." });
    }
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-2">
        <h1 className="mr-2 text-xl font-semibold">Plan editor</h1>
        <button className={btn} onClick={() => okToReplace() && load(blankDoc(), "Started a blank plan.")}>New blank</button>
        <button className={btn} onClick={() => okToReplace() && loadSample("plan_2bhk.json")}>Load sample 2BHK</button>
        <button className={btn} onClick={() => okToReplace() && loadSample("plan_g1_villa.json")}>Load sample villa</button>
        <label className={`${btn} cursor-pointer`}>
          Import JSON
          <input
            type="file"
            accept="application/json,.json"
            className="hidden"
            onChange={(e) => {
              const f = e.target.files?.[0];
              e.target.value = ""; // so picking the same file again still fires
              if (f && okToReplace()) importFile(f);
            }}
          />
        </label>
        <button
          className={btnPrimary}
          data-testid="export"
          disabled={!canExport}
          title={canExport ? undefined : "Fix the problems listed under Checks first"}
          onClick={() => download(doc.source ? `plan-based-on-sample-${doc.source}` : "plan.json", JSON.stringify(plan, null, 2))}
        >
          Export plan_json
        </button>
      </div>
      {doc.source && (
        <p className="inline-block rounded bg-amber-100 px-2 py-1 text-xs font-semibold text-amber-900" data-testid="sample-source">
          SAMPLE-BASED: this draft started from the sample {doc.source}. Start a new blank plan for your own house.
        </p>
      )}
      {!draftSaved && (
        <p role="status" className="text-xs font-medium text-amber-800" data-testid="draft-not-saved">
          This browser did not save the draft (storage is full or blocked). Export the plan_json to keep your work.
        </p>
      )}
      <p className="text-xs text-stone-500">
        Drafts stay in this browser. Saving to a project comes with the next API version; until then export the plan_json file.
      </p>
      {message && (
        <p role={message.kind === "error" ? "alert" : "status"} className={`rounded-md p-2 text-sm ${message.kind === "error" ? "bg-red-50 text-red-800" : "bg-emerald-50 text-emerald-800"}`}>
          {message.text}
        </p>
      )}

      <div className="grid gap-4 lg:grid-cols-[1fr_340px]">
        <section className="min-w-0">
          <div className="mb-2 flex flex-wrap items-center gap-2">
            <div className="inline-flex rounded-md border border-stone-300 bg-white p-0.5 text-sm">
              {doc.floors.map((f) => (
                <button key={f.level} onClick={() => { setLevel(f.level); setSelected(null); }} className={`rounded px-3 py-1 ${floorDoc.level === f.level ? "bg-amber-700 text-white" : ""}`}>
                  {f.level === 0 ? "Ground" : `Floor ${f.level}`}
                </button>
              ))}
            </div>
            <button className={btn} onClick={() => change(addFloor(doc))}>+ Floor</button>
            <button className={btn} disabled={doc.floors.length <= 1} onClick={() => { change(removeTopFloor(doc)); setLevel(0); }}>Remove top floor</button>
          </div>
          <div className="overflow-hidden rounded-lg border border-stone-200 bg-white" data-testid="editor-canvas">
            {floor.rooms.length === 0 ? (
              <div className="flex h-[50vh] items-center justify-center p-6 text-center text-stone-500">
                Add a room on the right to start drawing this floor.
              </div>
            ) : (
              <PlanView2D floor={floor} highlight={highlight} selected={selected} onSelect={setSelected} className="h-[60vh] w-full" />
            )}
          </div>
          <p className="mt-2 text-sm text-stone-600" data-testid="editor-stats">
            {stats.rooms} rooms · {stats.roomAreaM2.toFixed(1)} m² to wall centre-lines · {stats.wallLengthM.toFixed(1)} m of wall · {stats.doors} doors · {stats.windows} windows
          </p>
        </section>

        <aside className="space-y-4">
          {/* add room */}
          <div className="rounded-lg border border-stone-200 bg-white p-3">
            <p className="mb-2 font-medium">Add a room</p>
            <div className="grid grid-cols-3 gap-2">
              <label className="col-span-3 block text-xs text-stone-500">Type
                <select className="mt-0.5 w-full rounded border border-stone-300 bg-white px-2 py-1 text-sm text-stone-900" value={newRoom.type} onChange={(e) => setNewRoom({ ...newRoom, type: e.target.value })} data-testid="new-room-type">
                  {ROOM_TYPES.map((t) => <option key={t} value={t}>{roomLabel(t)}</option>)}
                </select>
              </label>
              <NumberField label="Width (x)" value={newRoom.w} min={0.6} onCommit={(w) => setNewRoom({ ...newRoom, w })} testId="new-room-w" />
              <NumberField label="Depth (y)" value={newRoom.d} min={0.6} onCommit={(d) => setNewRoom({ ...newRoom, d })} testId="new-room-d" />
              <div className="flex items-end">
                <button className={`${btnPrimary} w-full`} onClick={addRoomHere} data-testid="add-room">Add</button>
              </div>
            </div>
          </div>

          {/* selection */}
          {room && (
            <div className="space-y-2 rounded-lg border border-blue-200 bg-blue-50 p-3" data-testid="room-panel">
              <p className="font-medium">{roomLabel(room.type)} <span className="text-xs text-stone-500">{room.id}</span></p>
              <label className="block text-xs text-stone-500">Type
                <select className="mt-0.5 w-full rounded border border-stone-300 bg-white px-2 py-1 text-sm text-stone-900" value={room.type} onChange={(e) => change(updateRoom(doc, floorDoc.level, room.id, { type: e.target.value }))}>
                  {[...new Set([room.type, ...ROOM_TYPES])].map((t) => <option key={t} value={t}>{roomLabel(t)}</option>)}
                </select>
              </label>
              <div className="grid grid-cols-2 gap-2">
                <NumberField label="Left edge x" value={room.x} onCommit={(x) => change(updateRoom(doc, floorDoc.level, room.id, { x }))} />
                <NumberField label="Bottom edge y" value={room.y} onCommit={(y) => change(updateRoom(doc, floorDoc.level, room.id, { y }))} />
                <NumberField label="Width" value={room.w} min={0.6} onCommit={(w) => change(updateRoom(doc, floorDoc.level, room.id, { w }))} testId="room-w" />
                <NumberField label="Depth" value={room.d} min={0.6} onCommit={(d) => change(updateRoom(doc, floorDoc.level, room.id, { d }))} testId="room-d" />
              </div>
              <p className="text-sm">Area {(room.w * room.d).toFixed(2)} m² <span className="text-xs text-stone-500">(to wall centre-lines; the clear room is smaller by half of each wall)</span></p>
              <button className={btnDanger} onClick={() => { change(removeRoom(doc, floorDoc.level, room.id)); setSelected(null); }}>Delete room</button>
            </div>
          )}

          {wall && (
            <div className="space-y-2 rounded-lg border border-blue-200 bg-blue-50 p-3" data-testid="wall-panel">
              <p className="font-medium">Wall <span className="text-xs text-stone-500">{wall.id}</span></p>
              <p className="text-sm">{wallLength(wall).toFixed(2)} m long · {(wall.thickness * 1000).toFixed(0)} mm {beside.length ? "interior" : "exterior"}</p>
              <div className="flex flex-wrap gap-2">
                <button className={btn} onClick={() => change(addOpening(doc, floorDoc.level, wall, "door"))} data-testid="add-door">Add door</button>
                <button className={btn} onClick={() => change(addOpening(doc, floorDoc.level, wall, "window"))} data-testid="add-window">Add window</button>
                {beside.length > 0 && (
                  <button className={btn} onClick={() => { change(beside.reduce((d, [a, b]) => setOpen(d, floorDoc.level, a, b, true), doc)); setSelected(null); }}>
                    Remove wall (open plan)
                  </button>
                )}
              </div>
              <p className="text-xs text-stone-500">Walls follow the rooms: move or resize a room to move its walls.</p>
            </div>
          )}

          {opening && (
            <div className="space-y-2 rounded-lg border border-blue-200 bg-blue-50 p-3" data-testid="opening-panel">
              <p className="font-medium">{opening.type === "door" ? "Door" : "Window"} <span className="text-xs text-stone-500">{opening.id}</span></p>
              <div className="grid grid-cols-2 gap-2">
                <NumberField label="Width" value={opening.width} min={0.3} onCommit={(width) => change(updateOpening(doc, floorDoc.level, opening.id, { width }))} />
                {planOpening && (() => {
                  const w = floor.walls.find((x) => x.id === planOpening.wall)!;
                  return (
                    <NumberField label="From wall start" value={Math.round(planOpening.offset * 1000) / 1000} min={0} onCommit={(offset) => {
                      const [ux, uy] = wallDirection(w);
                      // keep the opening on its wall: clamp to [0, wall length - width]
                      const clamped = Math.min(Math.max(0, snap(offset)), Math.max(0, wallLength(w) - opening.width));
                      const mid = clamped + opening.width / 2;
                      change(updateOpening(doc, floorDoc.level, opening.id, { at: [w.from[0] + ux * mid, w.from[1] + uy * mid] }));
                    }} />
                  );
                })()}
                <NumberField label="Sill height" value={opening.sill} min={0} onCommit={(sill) => change(updateOpening(doc, floorDoc.level, opening.id, { sill }))} />
                <NumberField label="Head height" value={opening.head} min={0} onCommit={(head) => change(updateOpening(doc, floorDoc.level, opening.id, { head }))} />
              </div>
              {!planOpening && (
                <p className="text-xs text-red-700">
                  This {opening.type} is not placed on the plan (see Checks). Change its width, move the room back, or delete it.
                </p>
              )}
              <button className={btnDanger} onClick={() => { change(removeOpening(doc, floorDoc.level, opening.id)); setSelected(null); }}>Delete {opening.type}</button>
            </div>
          )}

          {!room && !wall && !opening && (
            <p className="text-sm text-stone-500">Tap a room to change its size, or a wall to add a door or window.</p>
          )}

          {floorDoc.open.length > 0 && (
            <div className="rounded-lg border border-stone-200 bg-white p-3 text-sm">
              <p className="mb-1 font-medium">Open plan (no wall between)</p>
              <ul className="space-y-1">
                {floorDoc.open.map(([a, b]) => (
                  <li key={`${a}|${b}`} className="flex items-center justify-between gap-2">
                    <span>{a} ↔ {b}</span>
                    <button className="text-xs text-amber-700 hover:underline" onClick={() => change(setOpen(doc, floorDoc.level, a, b, false))}>Add wall back</button>
                  </li>
                ))}
              </ul>
            </div>
          )}

          {/* checks */}
          <div className="rounded-lg border border-stone-200 bg-white p-3 text-sm" data-testid="editor-checks">
            <p className="mb-1 font-medium">Checks</p>
            {issues.length === 0 && shape.ok ? (
              <p className="text-emerald-700">No problems found by the editor. Full rule checks run when the design is saved to a project.</p>
            ) : (
              <ul className="list-disc space-y-1 pl-4 text-red-800">
                {!shape.ok && shape.issues.slice(0, 5).map((i, n) => <li key={`s${n}`}>{i.path}: {i.message}</li>)}
                {issues.map((i, n) => (
                  <li key={n}>
                    <button className="text-left hover:underline" onClick={() => { setLevel(i.level); setSelected(i.ids[0] ?? null); }}>
                      {i.level === 0 ? "Ground" : `Floor ${i.level}`}: {i.message}
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </div>

          <PlanImportPanel />
        </aside>
      </div>
    </div>
  );
}
