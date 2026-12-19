// Pure geometry on plan_json. No React, no DOM: used by the 2D viewer, the 3D view, the editor
// and the tests. Units are metres throughout.
//
// Conventions (docs/decisions.md):
// - An opening's `offset` is measured from wall.from to the near edge of the opening, along
//   the wall; the opening spans [offset, offset + width].
// - Element ids are unique across the whole plan.

import type { ElementKind, Floor, Opening, Plan, Point, Room, Wall } from "./types";

/** Floor-to-floor height used for drawing only. plan_json has no heights yet. */
export const STOREY_HEIGHT_M = 3.0;
export const EPS = 1e-9;

export interface Bounds {
  minX: number;
  minY: number;
  maxX: number;
  maxY: number;
}

/** Signed shoelace area: positive when the points run anticlockwise. */
export function signedArea(polygon: readonly Point[]): number {
  let twice = 0;
  for (let i = 0; i < polygon.length; i++) {
    const [x0, y0] = polygon[i];
    const [x1, y1] = polygon[(i + 1) % polygon.length];
    twice += x0 * y1 - x1 * y0;
  }
  return twice / 2;
}

export function polygonArea(polygon: readonly Point[]): number {
  return Math.abs(signedArea(polygon));
}

/** Area-weighted centroid; falls back to the vertex average for degenerate polygons. */
export function polygonCentroid(polygon: readonly Point[]): Point {
  const a = signedArea(polygon);
  if (Math.abs(a) < EPS) {
    const n = polygon.length || 1;
    return [
      polygon.reduce((s, p) => s + p[0], 0) / n,
      polygon.reduce((s, p) => s + p[1], 0) / n,
    ];
  }
  let cx = 0;
  let cy = 0;
  for (let i = 0; i < polygon.length; i++) {
    const [x0, y0] = polygon[i];
    const [x1, y1] = polygon[(i + 1) % polygon.length];
    const cross = x0 * y1 - x1 * y0;
    cx += (x0 + x1) * cross;
    cy += (y0 + y1) * cross;
  }
  return [cx / (6 * a), cy / (6 * a)];
}

export function wallLength(wall: Pick<Wall, "from" | "to">): number {
  return Math.hypot(wall.to[0] - wall.from[0], wall.to[1] - wall.from[1]);
}

/** Unit vector from wall.from to wall.to; [0, 0] for a zero-length wall. */
export function wallDirection(wall: Pick<Wall, "from" | "to">): Point {
  const len = wallLength(wall);
  if (len < EPS) return [0, 0];
  return [(wall.to[0] - wall.from[0]) / len, (wall.to[1] - wall.from[1]) / len];
}

/** Unit normal, 90 degrees anticlockwise from the wall direction. */
export function wallNormal(wall: Pick<Wall, "from" | "to">): Point {
  const [ux, uy] = wallDirection(wall);
  return [-uy, ux];
}

/** Point at `distance` metres from wall.from along the wall. */
export function pointAlongWall(wall: Pick<Wall, "from" | "to">, distance: number): Point {
  const [ux, uy] = wallDirection(wall);
  return [wall.from[0] + ux * distance, wall.from[1] + uy * distance];
}

/** The opening's two end points on the wall centre line: [near edge, far edge]. */
export function openingSegment(wall: Wall, opening: Opening): [Point, Point] {
  return [
    pointAlongWall(wall, opening.offset),
    pointAlongWall(wall, opening.offset + opening.width),
  ];
}

/** True when the opening lies fully inside its wall (same tolerance as the Python validator). */
export function openingFitsWall(wall: Wall, opening: Opening): boolean {
  return opening.offset >= -1e-6 && opening.offset + opening.width <= wallLength(wall) + 1e-6;
}

/** Corners of a wall drawn as a rectangle of its thickness around the centre line. */
export function wallOutline(wall: Wall): [Point, Point, Point, Point] {
  const [nx, ny] = wallNormal(wall);
  const h = wall.thickness / 2;
  const [x0, y0] = wall.from;
  const [x1, y1] = wall.to;
  return [
    [x0 + nx * h, y0 + ny * h],
    [x1 + nx * h, y1 + ny * h],
    [x1 - nx * h, y1 - ny * h],
    [x0 - nx * h, y0 - ny * h],
  ];
}

function extend(b: Bounds, [x, y]: Point): Bounds {
  return {
    minX: Math.min(b.minX, x),
    minY: Math.min(b.minY, y),
    maxX: Math.max(b.maxX, x),
    maxY: Math.max(b.maxY, y),
  };
}

const EMPTY: Bounds = { minX: Infinity, minY: Infinity, maxX: -Infinity, maxY: -Infinity };

export function floorBounds(floor: Floor): Bounds {
  let b = EMPTY;
  for (const r of floor.rooms) for (const p of r.polygon) b = extend(b, p);
  for (const w of floor.walls) for (const p of wallOutline(w)) b = extend(b, p);
  for (const c of floor.columns) {
    b = extend(b, [c.at[0] - c.size[0] / 2, c.at[1] - c.size[1] / 2]);
    b = extend(b, [c.at[0] + c.size[0] / 2, c.at[1] + c.size[1] / 2]);
  }
  return b;
}

/** Bounds over every floor; all zeros for an empty plan. */
export function planBounds(plan: Plan): Bounds {
  let b = EMPTY;
  for (const f of plan.floors) {
    const fb = floorBounds(f);
    if (fb.minX > fb.maxX) continue;
    b = extend(extend(b, [fb.minX, fb.minY]), [fb.maxX, fb.maxY]);
  }
  return b.minX > b.maxX ? { minX: 0, minY: 0, maxX: 0, maxY: 0 } : b;
}

export interface FloorStats {
  level: number;
  rooms: number;
  /**
   * Sum of room polygon areas. Rooms are drawn to wall centre-lines, so this is a centre-line
   * area, larger than the carpet area (which stops at the wall faces).
   */
  roomAreaM2: number;
  wallLengthM: number;
  doors: number;
  windows: number;
  columns: number;
}

export function floorStats(floor: Floor): FloorStats {
  return {
    level: floor.level,
    rooms: floor.rooms.length,
    roomAreaM2: floor.rooms.reduce((s, r) => s + polygonArea(r.polygon), 0),
    wallLengthM: floor.walls.reduce((s, w) => s + wallLength(w), 0),
    doors: floor.openings.filter((o) => o.type === "door").length,
    windows: floor.openings.filter((o) => o.type === "window").length,
    columns: floor.columns.length,
  };
}

export interface ElementRef {
  id: string;
  kind: ElementKind;
  level: number;
}

/** Index of every element id → its kind and floor, so findings can highlight elements. */
export function indexElements(plan: Plan): Map<string, ElementRef> {
  const index = new Map<string, ElementRef>();
  for (const f of plan.floors) {
    const add = (id: string, kind: ElementKind) => {
      if (!index.has(id)) index.set(id, { id, kind, level: f.level });
    };
    f.rooms.forEach((r) => add(r.id, "room"));
    f.walls.forEach((w) => add(w.id, "wall"));
    f.openings.forEach((o) => add(o.id, "opening"));
    f.columns.forEach((c) => add(c.id, "column"));
  }
  return index;
}

/** Room widths along x and y of its bounding box: a quick "3.0 x 4.2 m" label. */
export function roomSize(room: Room): { w: number; d: number } {
  const xs = room.polygon.map((p) => p[0]);
  const ys = room.polygon.map((p) => p[1]);
  return { w: Math.max(...xs) - Math.min(...xs), d: Math.max(...ys) - Math.min(...ys) };
}

export function snap(value: number, step = 0.05): number {
  const s = Math.round(value / step) * step;
  // Trim float noise such as 0.30000000000000004 so ids and labels stay clean.
  return Math.round(s * 1e6) / 1e6;
}

export function formatMetres(value: number): string {
  return `${value.toFixed(2)} m`;
}

export function formatArea(value: number): string {
  return `${value.toFixed(1)} m²`;
}

/**
 * Marker point of an element on this floor: room -> centroid; wall -> midpoint of from/to;
 * opening -> midpoint of its segment (null if its wall is missing); column -> at.
 * null when the id is not on this floor.
 */
export function elementAnchor(floor: Floor, id: string): Point | null {
  const room = floor.rooms.find((r) => r.id === id);
  if (room) return polygonCentroid(room.polygon);
  const wall = floor.walls.find((w) => w.id === id);
  if (wall) return [(wall.from[0] + wall.to[0]) / 2, (wall.from[1] + wall.to[1]) / 2];
  const opening = floor.openings.find((o) => o.id === id);
  if (opening) {
    const host = floor.walls.find((w) => w.id === opening.wall);
    if (!host) return null;
    const [a, b] = openingSegment(host, opening);
    return [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2];
  }
  const column = floor.columns.find((c) => c.id === id);
  return column ? [column.at[0], column.at[1]] : null;
}
