// Room-first plan editor model (local only; saving to the server waits for CR-19).
//
// The user enters rooms as axis-aligned rectangles with exact measurements. Walls are not
// drawn by hand: they are generated from the room edges, so they always close the rooms.
// - An edge with a room on one side only is an exterior wall (EXTERIOR_WALL_M thick).
// - An edge shared by two rooms is an interior wall (INTERIOR_WALL_M thick), unless the user
//   marked that pair of rooms as open plan (`open`), for example living and dining.
// Doors and windows are stored by the point at their centre, so they stay on the right wall
// when walls are regenerated; toPlan() turns that point into the contract's wall + offset.
//
// toPlan() returns plan_json plus editor issues. Full checks (reachability, overlaps the
// editor cannot see) are the server's Python validator; the browser also runs the schema.

import type { Floor, Opening, OpeningType, Plan, Point, Wall } from "./types";
import { snap, wallDirection, wallLength } from "./geometry";

export const EXTERIOR_WALL_M = 0.23;
export const INTERIOR_WALL_M = 0.115;
export const MIN_ROOM_M = 0.6;
const TOL = 1e-6;
const ON_WALL_TOL = 0.01;

export const OPENING_DEFAULTS: Record<OpeningType, { width: number; sill: number; head: number }> = {
  door: { width: 0.9, sill: 0, head: 2.1 },
  window: { width: 1.2, sill: 0.9, head: 2.1 },
};

export const ROOM_TYPES = [
  "living", "dining", "kitchen", "bedroom", "toilet", "puja", "stairs",
  "passage", "store", "balcony", "parking", "utility", "study",
] as const;

export interface EditorRoom {
  id: string;
  type: string;
  /** Lower-left corner and size, metres. */
  x: number;
  y: number;
  w: number;
  d: number;
}

export interface EditorOpening {
  id: string;
  type: OpeningType;
  /** Centre of the opening on the wall centre line. */
  at: Point;
  width: number;
  sill: number;
  head: number;
}

export interface EditorFloor {
  level: number;
  rooms: EditorRoom[];
  openings: EditorOpening[];
  /** Room pairs with no wall on their shared edge (open plan). Each pair is sorted. */
  open: [string, string][];
}

export interface EditorDoc {
  floors: EditorFloor[];
  /** Set when the draft started from a sample fixture, so it is never passed off as real. */
  source?: string;
}

export interface EditorIssue {
  level: number;
  ids: string[];
  message: string;
}

export function blankDoc(): EditorDoc {
  return { floors: [{ level: 0, rooms: [], openings: [], open: [] }] };
}

const cm = (v: number) => Math.round(v * 100);

/** Lowercase id fragment that fits the schema id pattern ^[a-z][a-z0-9_-]*$. */
export function slug(text: string): string {
  const s = text.toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^_+|_+$/g, "");
  return s && /^[a-z]/.test(s) ? s : `x_${s || "item"}`;
}

function usedIds(doc: EditorDoc): Set<string> {
  const ids = new Set<string>();
  for (const f of doc.floors) {
    f.rooms.forEach((r) => ids.add(r.id));
    f.openings.forEach((o) => ids.add(o.id));
  }
  return ids;
}

function nextId(doc: EditorDoc, prefix: string): string {
  const used = usedIds(doc);
  for (let n = 1; ; n++) {
    const id = `${prefix}${n}`;
    if (!used.has(id)) return id;
  }
}

// ---------------------------------------------------------------------------
// edits (all return a new document; the input is never mutated)

function mapFloor(doc: EditorDoc, level: number, fn: (f: EditorFloor) => EditorFloor): EditorDoc {
  return { ...doc, floors: doc.floors.map((f) => (f.level === level ? fn(f) : f)) };
}

export function addRoom(doc: EditorDoc, level: number, room: Omit<EditorRoom, "id">): EditorDoc {
  const id = nextId(doc, `f${level}_${slug(room.type)}`);
  const clean = normaliseRoom({ ...room, id });
  return mapFloor(doc, level, (f) => ({ ...f, rooms: [...f.rooms, clean] }));
}

export function updateRoom(doc: EditorDoc, level: number, id: string, patch: Partial<Omit<EditorRoom, "id">>): EditorDoc {
  return mapFloor(doc, level, (f) => ({
    ...f,
    // only the fields being changed are snapped: an imported room at 1 cm keeps the rest
    rooms: f.rooms.map((r) => (r.id === id ? { ...r, ...normalisePatch(patch) } : r)),
  }));
}

export function removeRoom(doc: EditorDoc, level: number, id: string): EditorDoc {
  return mapFloor(doc, level, (f) => ({
    ...f,
    rooms: f.rooms.filter((r) => r.id !== id),
    open: f.open.filter(([a, b]) => a !== id && b !== id),
  }));
}

function pair(a: string, b: string): [string, string] {
  return a < b ? [a, b] : [b, a];
}

/** Open plan: remove the wall between two rooms, or put it back. */
export function setOpen(doc: EditorDoc, level: number, a: string, b: string, open: boolean): EditorDoc {
  const [p, q] = pair(a, b);
  return mapFloor(doc, level, (f) => {
    const rest = f.open.filter(([x, y]) => !(x === p && y === q));
    return { ...f, open: open ? [...rest, [p, q]] : rest };
  });
}

/**
 * Every pair of rooms on either side of an interior wall (a merged wall can run past several
 * rooms), or an empty list for an exterior wall.
 */
export function roomsBesideWall(floor: EditorFloor, wall: Wall): [string, string][] {
  const out: [string, string][] = [];
  for (const piece of wallPieces(floor.rooms)) {
    if (piece.rooms.length !== 2) continue;
    const mid = (piece.a + piece.b) / 200;
    const pt: Point = piece.horizontal ? [mid, piece.at] : [piece.at, mid];
    const p = pair(piece.rooms[0], piece.rooms[1]);
    if (wallAt([wall], pt) && !out.some(([a, b]) => a === p[0] && b === p[1])) out.push(p);
  }
  return out;
}

function normaliseRoom(r: EditorRoom): EditorRoom {
  return { ...r, ...normalisePatch(r) };
}

/** Snaps to 5 cm (and a 0.6 m minimum size) only the fields present in the patch. */
function normalisePatch(p: Partial<Omit<EditorRoom, "id">>): Partial<Omit<EditorRoom, "id">> {
  const out = { ...p };
  if (p.type !== undefined) out.type = p.type.trim() || "room";
  if (p.x !== undefined) out.x = snap(p.x);
  if (p.y !== undefined) out.y = snap(p.y);
  if (p.w !== undefined) out.w = Math.max(MIN_ROOM_M, snap(p.w));
  if (p.d !== undefined) out.d = Math.max(MIN_ROOM_M, snap(p.d));
  return out;
}

/** Adds a door or window centred on a generated wall. */
export function addOpening(doc: EditorDoc, level: number, wall: Wall, type: OpeningType): EditorDoc {
  const len = wallLength(wall);
  const def = OPENING_DEFAULTS[type];
  const width = Math.min(def.width, Math.max(0.3, snap(len - 0.2)));
  const [ux, uy] = wallDirection(wall);
  // snap the distance along the wall only: snapping across it would move the opening off a
  // wall that is not on the 5 cm grid (an imported wall at x = 3.12)
  const mid = snap(len / 2);
  const exact = (v: number) => Math.round(v * 1e6) / 1e6;
  const at: Point = [exact(wall.from[0] + ux * mid), exact(wall.from[1] + uy * mid)];
  const id = nextId(doc, `f${level}_${type === "door" ? "d" : "win"}`);
  return mapFloor(doc, level, (f) => ({ ...f, openings: [...f.openings, { id, type, at, ...def, width }] }));
}

export function updateOpening(doc: EditorDoc, level: number, id: string, patch: Partial<Omit<EditorOpening, "id">>): EditorDoc {
  return mapFloor(doc, level, (f) => ({
    ...f,
    openings: f.openings.map((o) =>
      o.id === id
        ? {
            ...o,
            ...patch,
            // the centre is kept exact; callers snap the offset they show to the user
            at: patch.at ? [Math.round(patch.at[0] * 1e6) / 1e6, Math.round(patch.at[1] * 1e6) / 1e6] : o.at,
            width: patch.width !== undefined ? Math.max(0.3, snap(patch.width)) : o.width,
          }
        : o,
    ),
  }));
}

export function removeOpening(doc: EditorDoc, level: number, id: string): EditorDoc {
  return mapFloor(doc, level, (f) => ({ ...f, openings: f.openings.filter((o) => o.id !== id) }));
}

/** Adds an empty floor on top. Levels stay 0, 1, 2... with no gaps. */
export function addFloor(doc: EditorDoc): EditorDoc {
  const level = doc.floors.length ? Math.max(...doc.floors.map((f) => f.level)) + 1 : 0;
  return { ...doc, floors: [...doc.floors, { level, rooms: [], openings: [], open: [] }] };
}

/** Only the top floor can be removed, so levels never get a gap; the ground floor stays. */
export function removeTopFloor(doc: EditorDoc): EditorDoc {
  if (doc.floors.length <= 1) return doc;
  const top = Math.max(...doc.floors.map((f) => f.level));
  return { ...doc, floors: doc.floors.filter((f) => f.level !== top) };
}

// ---------------------------------------------------------------------------
// walls from rooms

interface Span {
  a: number;
  b: number;
  room: string;
}

/** A piece of a room edge between two corners, with the rooms that have an edge there. */
export interface WallPiece {
  horizontal: boolean;
  /** y of a horizontal line, x of a vertical one (metres). */
  at: number;
  /** Ends along the line, in whole centimetres. */
  a: number;
  b: number;
  rooms: string[];
}

/**
 * Room edges grouped by line (horizontal by y, vertical by x) and cut at every room corner on
 * that line. Each piece lists the rooms with an edge there: one room = exterior, two = shared.
 */
export function wallPieces(rooms: readonly EditorRoom[]): WallPiece[] {
  const lines = new Map<string, { horizontal: boolean; at: number; spans: Span[] }>();
  const addEdge = (horizontal: boolean, at: number, a: number, b: number, room: string) => {
    const key = `${horizontal ? "h" : "v"}:${cm(at)}`;
    const line = lines.get(key) ?? { horizontal, at, spans: [] };
    line.spans.push({ a: Math.min(a, b), b: Math.max(a, b), room });
    lines.set(key, line);
  };
  for (const r of rooms) {
    addEdge(true, r.y, r.x, r.x + r.w, r.id);
    addEdge(true, r.y + r.d, r.x, r.x + r.w, r.id);
    addEdge(false, r.x, r.y, r.y + r.d, r.id);
    addEdge(false, r.x + r.w, r.y, r.y + r.d, r.id);
  }
  const out: WallPiece[] = [];
  for (const key of [...lines.keys()].sort()) {
    const { horizontal, at, spans } = lines.get(key)!;
    const cuts = [...new Set(spans.flatMap((s) => [cm(s.a), cm(s.b)]))].sort((p, q) => p - q);
    for (let i = 0; i + 1 < cuts.length; i++) {
      const [a, b] = [cuts[i], cuts[i + 1]];
      const here = [...new Set(spans.filter((s) => cm(s.a) <= a && cm(s.b) >= b).map((s) => s.room))].sort();
      if (here.length) out.push({ horizontal, at, a, b, rooms: here });
    }
  }
  return out;
}

/**
 * Walls for one floor from its room pieces. A shared piece between an open-plan pair gets no
 * wall. Neighbouring pieces on the same line with the same exterior/interior kind merge.
 */
export function generateWalls(level: number, rooms: readonly EditorRoom[], open: readonly [string, string][] = []): Wall[] {
  const openKeys = new Set(open.map(([a, b]) => pair(a, b).join("|")));
  const walls: Wall[] = [];
  let run: (WallPiece & { interior: boolean }) | null = null;
  const flush = () => {
    if (!run) return;
    const { horizontal, at } = run;
    const a = run.a / 100;
    const b = run.b / 100;
    const id = `w${level}_${horizontal ? "h" : "v"}${cm(at)}_${run.a}_${run.b}`.replace(/-/g, "m");
    walls.push({
      id,
      from: horizontal ? [a, at] : [at, a],
      to: horizontal ? [b, at] : [at, b],
      thickness: run.interior ? INTERIOR_WALL_M : EXTERIOR_WALL_M,
    });
    run = null;
  };
  for (const piece of wallPieces(rooms)) {
    const isOpen = piece.rooms.length === 2 && openKeys.has(piece.rooms.join("|"));
    if (isOpen) {
      flush();
      continue;
    }
    const interior = piece.rooms.length >= 2;
    const sameLine = run && run.horizontal === piece.horizontal && cm(run.at) === cm(piece.at);
    if (run && sameLine && run.b === piece.a && run.interior === interior) run.b = piece.b;
    else {
      flush();
      run = { ...piece, interior };
    }
  }
  flush();
  return walls;
}

// ---------------------------------------------------------------------------
// conversion

function wallAt(walls: readonly Wall[], at: Point): { wall: Wall; along: number } | null {
  for (const w of walls) {
    const len = wallLength(w);
    const [ux, uy] = wallDirection(w);
    const dx = at[0] - w.from[0];
    const dy = at[1] - w.from[1];
    const along = dx * ux + dy * uy;
    const off = Math.abs(dx * -uy + dy * ux);
    if (off <= ON_WALL_TOL && along >= -TOL && along <= len + TOL) return { wall: w, along };
  }
  return null;
}

function overlapArea(a: EditorRoom, b: EditorRoom): number {
  const w = Math.min(a.x + a.w, b.x + b.w) - Math.max(a.x, b.x);
  const d = Math.min(a.y + a.d, b.y + b.d) - Math.max(a.y, b.y);
  return w > 0 && d > 0 ? w * d : 0;
}

/** plan_json for the whole document, plus the problems the editor can see itself. */
export function toPlan(doc: EditorDoc): { plan: Plan; issues: EditorIssue[] } {
  const issues: EditorIssue[] = [];
  const floors: Floor[] = [...doc.floors]
    .sort((a, b) => a.level - b.level)
    .map((f) => {
      const walls = generateWalls(f.level, f.rooms, f.open);
      for (let i = 0; i < f.rooms.length; i++) {
        for (let j = i + 1; j < f.rooms.length; j++) {
          const area = overlapArea(f.rooms[i], f.rooms[j]);
          if (area > 1e-4) {
            issues.push({ level: f.level, ids: [f.rooms[i].id, f.rooms[j].id], message: `Rooms overlap by ${area.toFixed(2)} m²` });
          }
        }
      }
      const openings: Opening[] = [];
      const spans = new Map<string, [number, number, string][]>();
      for (const o of f.openings) {
        const hit = wallAt(walls, o.at);
        if (!hit) {
          issues.push({ level: f.level, ids: [o.id], message: `${o.type} ${o.id} is not on a wall any more` });
          continue;
        }
        const len = wallLength(hit.wall);
        const offset = Math.round((hit.along - o.width / 2) * 1e6) / 1e6;
        if (offset < -TOL || offset + o.width > len + TOL) {
          issues.push({ level: f.level, ids: [o.id, hit.wall.id], message: `${o.type} ${o.id} (${o.width.toFixed(2)} m) does not fit on its ${len.toFixed(2)} m wall` });
          continue;
        }
        if (o.sill >= o.head) {
          issues.push({ level: f.level, ids: [o.id], message: `${o.type} ${o.id}: sill must be below head` });
          continue;
        }
        const taken = spans.get(hit.wall.id) ?? [];
        const clash = taken.find(([a, b]) => offset < b - TOL && a < offset + o.width - TOL);
        if (clash) {
          issues.push({ level: f.level, ids: [o.id, clash[2]], message: `${o.id} overlaps ${clash[2]} on the same wall` });
          continue;
        }
        taken.push([offset, offset + o.width, o.id]);
        spans.set(hit.wall.id, taken);
        openings.push({ id: o.id, wall: hit.wall.id, type: o.type, offset: Math.max(0, offset), width: o.width, sill: o.sill, head: o.head });
      }
      return {
        level: f.level,
        rooms: f.rooms.map((r) => ({
          id: r.id,
          type: r.type,
          polygon: [[r.x, r.y], [r.x + r.w, r.y], [r.x + r.w, r.y + r.d], [r.x, r.y + r.d]] as Point[],
        })),
        walls,
        openings,
        columns: [],
      };
    });
  return { plan: { units: "m", floors }, issues };
}

/**
 * Loads a plan_json into the editor. Only axis-aligned rectangular rooms can be edited for now;
 * other plans are refused with a reason. Walls are regenerated, so imported wall thicknesses
 * and columns are not kept.
 */
export function fromPlan(plan: Plan): { ok: true; doc: EditorDoc } | { ok: false; reason: string } {
  // Project rules the JSON schema cannot express (docs/decisions.md).
  const levels = plan.floors.map((f) => f.level).sort((a, b) => a - b);
  if (levels.some((l, i) => l !== i)) {
    return { ok: false, reason: `floor levels must run 0, 1, 2... with no gaps or repeats; got ${levels.join(", ")}` };
  }
  const seen = new Set<string>();
  for (const f of plan.floors) {
    for (const el of [...f.rooms, ...f.walls, ...f.openings, ...f.columns]) {
      if (seen.has(el.id)) return { ok: false, reason: `id '${el.id}' is used twice; ids must be unique across the plan` };
      seen.add(el.id);
    }
  }

  const floors: EditorFloor[] = [];
  for (const f of plan.floors) {
    const rooms: EditorRoom[] = [];
    for (const r of f.rooms) {
      const xs = [...new Set(r.polygon.map((p) => cm(p[0])))].sort((a, b) => a - b);
      const ys = [...new Set(r.polygon.map((p) => cm(p[1])))].sort((a, b) => a - b);
      // exactly the four corners of an axis-aligned rectangle, each once
      const corners = new Set(r.polygon.map((p) => `${cm(p[0])},${cm(p[1])}`));
      const isRect =
        r.polygon.length === 4 && xs.length === 2 && ys.length === 2 && corners.size === 4 &&
        [xs[0], xs[1]].every((x) => [ys[0], ys[1]].every((y) => corners.has(`${x},${y}`)));
      if (!isRect) {
        return { ok: false, reason: `room '${r.id}' is not an axis-aligned rectangle; the editor only edits rectangular rooms for now` };
      }
      const [x0, x1] = xs.map((v) => v / 100);
      const [y0, y1] = ys.map((v) => v / 100);
      rooms.push({ id: r.id, type: r.type, x: x0, y: y0, w: x1 - x0, d: y1 - y0 });
    }
    const walls = new Map(f.walls.map((w) => [w.id, w]));
    const openings: EditorOpening[] = [];
    for (const o of f.openings) {
      const w = walls.get(o.wall);
      if (!w) return { ok: false, reason: `opening '${o.id}' is on unknown wall '${o.wall}'` };
      const [ux, uy] = wallDirection(w);
      const mid = o.offset + o.width / 2;
      // keep the exact centre: snapping here would move a 0.75 m door by 2.5 cm
      const exact = (v: number) => Math.round(v * 1e6) / 1e6;
      openings.push({ id: o.id, type: o.type, at: [exact(w.from[0] + ux * mid), exact(w.from[1] + uy * mid)], width: o.width, sill: o.sill, head: o.head });
    }
    // A shared edge with no wall in the source plan is open plan (e.g. living and dining).
    const open: [string, string][] = [];
    for (const piece of wallPieces(rooms)) {
      if (piece.rooms.length !== 2) continue;
      const mid = (piece.a + piece.b) / 200;
      const pt: Point = piece.horizontal ? [mid, piece.at] : [piece.at, mid];
      const key = piece.rooms.join("|");
      if (!wallAt(f.walls, pt) && !open.some((p) => p.join("|") === key)) open.push([piece.rooms[0], piece.rooms[1]]);
    }
    floors.push({ level: f.level, rooms, openings, open });
  }
  return { ok: true, doc: { floors: floors.length ? floors : blankDoc().floors } };
}
