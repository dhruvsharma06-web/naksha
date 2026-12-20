// Walk mode maths (F2.2). Pure: no React, no three.js. The 3D component only feeds keys in and
// puts the camera where stepPose says.
//
// Rules (docs/decisions.md): you walk one floor at eye height; wall pieces that touch the floor
// and are taller than STEP_M block you (so windows do), columns block you, doors that have a room
// on both sides are open, and doors with open space or no room on one side (outside doors) are
// treated as closed. Plan frame: +x east, +y north, heading 0 = +x, pi/2 = +y.

import {
  floorBounds,
  polygonArea,
  polygonCentroid,
  STOREY_HEIGHT_M,
  wallDirection,
  wallNormal,
  type Bounds,
} from "./geometry";
import { boxPlacement, wallBoxes } from "./mesh";
import type { Floor, Opening, Point, Room } from "./types";
import { roomLabel } from "../ui/rooms";

export const PLAYER_RADIUS_M = 0.2;
export const EYE_HEIGHT_M = 1.6;
export const WALK_SPEED_M_S = 1.4;
export const TURN_SPEED_RAD_S = 1.8;
export const STEP_M = 0.2;
export const MAX_SUBSTEP_M = 0.05;
export const MAX_DT_S = 0.1;
export const PROBE_M = 0.05;
export const GRID_CELL_M = 0.1;

/** Oriented rectangle: centre, half-length hx along (ux,uy), half-width hy across. */
export interface Box {
  id: string;
  cx: number;
  cy: number;
  hx: number;
  hy: number;
  ux: number;
  uy: number;
}

export interface Pose {
  x: number;
  y: number;
  /** Radians, plan frame, 0 = +x (east), pi/2 = +y (north). */
  heading: number;
}

export interface WalkInput {
  forward: -1 | 0 | 1;
  /** +1 = left (anticlockwise). */
  turn: -1 | 0 | 1;
}

export interface WalkButtons {
  forward: boolean;
  back: boolean;
  left: boolean;
  right: boolean;
}

export interface WalkStart {
  roomId: string;
  at: Point;
  heading: number;
}

export interface Reachability {
  startRoomId: string | null;
  reached: string[];
  unreachable: string[];
}

/** Even-odd ray cast. */
export function pointInPolygon(p: Point, polygon: readonly Point[]): boolean {
  let inside = false;
  for (let i = 0, j = polygon.length - 1; i < polygon.length; j = i++) {
    const [xi, yi] = polygon[i];
    const [xj, yj] = polygon[j];
    if (yi > p[1] !== yj > p[1] && p[0] < ((xj - xi) * (p[1] - yi)) / (yj - yi) + xi) inside = !inside;
  }
  return inside;
}

/** First room containing p. */
export function roomAt(floor: Floor, p: Point): Room | null {
  return floor.rooms.find((r) => pointInPolygon(p, r.polygon)) ?? null;
}

/** Rooms on the two sides of an opening: probe centre +/- normal*(thickness/2 + PROBE_M). Missing wall -> [null, null]. */
export function openingSides(floor: Floor, o: Opening): [Room | null, Room | null] {
  const wall = floor.walls.find((w) => w.id === o.wall);
  if (!wall) return [null, null];
  const [ux, uy] = wallDirection(wall);
  const [nx, ny] = wallNormal(wall);
  const mid = o.offset + o.width / 2;
  const cx = wall.from[0] + ux * mid;
  const cy = wall.from[1] + uy * mid;
  const d = wall.thickness / 2 + PROBE_M;
  return [roomAt(floor, [cx + nx * d, cy + ny * d]), roomAt(floor, [cx - nx * d, cy - ny * d])];
}

/** type === "door" and both sides are rooms. */
export function isInnerDoor(floor: Floor, o: Opening): boolean {
  if (o.type !== "door") return false;
  const [a, b] = openingSides(floor, o);
  return a !== null && b !== null;
}

/**
 * Solid boxes you cannot walk through: wall pieces touching the floor and taller than STEP_M
 * (inner doors are cut out; windows and outside doors stay solid), and columns.
 */
export function walkObstacles(floor: Floor): Box[] {
  const inner = floor.openings.filter((o) => isInnerDoor(floor, o));
  const boxes: Box[] = [];
  for (const w of floor.walls) {
    const [ux, uy] = wallDirection(w);
    for (const b of wallBoxes(w, inner, STOREY_HEIGHT_M)) {
      if (!(b.z0 < 1e-6 && b.z1 > STEP_M)) continue;
      const p = boxPlacement(w, b);
      boxes.push({ id: w.id, cx: p.cx, cy: p.cy, hx: p.length / 2, hy: w.thickness / 2, ux, uy });
    }
  }
  for (const c of floor.columns) {
    boxes.push({ id: c.id, cx: c.at[0], cy: c.at[1], hx: c.size[0] / 2, hy: c.size[1] / 2, ux: 1, uy: 0 });
  }
  return boxes;
}

function distanceToBox(p: Point, b: Box): number {
  const dx = p[0] - b.cx;
  const dy = p[1] - b.cy;
  const lx = dx * b.ux + dy * b.uy;
  const ly = -dx * b.uy + dy * b.ux;
  return Math.hypot(Math.max(Math.abs(lx) - b.hx, 0), Math.max(Math.abs(ly) - b.hy, 0));
}

/** Circle-vs-box: true when the distance from p to any box is below radius (strict). */
export function hits(p: Point, obstacles: readonly Box[], radius: number = PLAYER_RADIUS_M): boolean {
  return obstacles.some((b) => distanceToBox(p, b) < radius);
}

/** Moves in substeps of at most MAX_SUBSTEP_M; per substep tries (dx,dy), then (dx,0), then (0,dy), else stops. */
export function slide(from: Point, delta: Point, obstacles: readonly Box[], radius: number = PLAYER_RADIUS_M): Point {
  const n = Math.max(1, Math.ceil(Math.hypot(delta[0], delta[1]) / MAX_SUBSTEP_M - 1e-9));
  const dx = delta[0] / n;
  const dy = delta[1] / n;
  let [x, y] = from;
  for (let i = 0; i < n; i++) {
    if (!hits([x + dx, y + dy], obstacles, radius)) {
      x += dx;
      y += dy;
    } else if (dx !== 0 && !hits([x + dx, y], obstacles, radius)) {
      x += dx;
    } else if (dy !== 0 && !hits([x, y + dy], obstacles, radius)) {
      y += dy;
    } else {
      break;
    }
  }
  return [x, y];
}

/** One frame: turn, then move forward/back via slide, then keep inside the floor bounds. */
export function stepPose(pose: Pose, input: WalkInput, dt: number, obstacles: readonly Box[], bounds: Bounds): Pose {
  const t = Math.min(Math.max(Number.isFinite(dt) ? dt : 0, 0), MAX_DT_S);
  const raw = pose.heading + input.turn * TURN_SPEED_RAD_S * t;
  const heading = Math.atan2(Math.sin(raw), Math.cos(raw));
  const dist = input.forward * WALK_SPEED_M_S * t;
  const [mx, my] = slide([pose.x, pose.y], [Math.cos(heading) * dist, Math.sin(heading) * dist], obstacles);
  const x = Math.min(Math.max(mx, bounds.minX), bounds.maxX);
  const y = Math.min(Math.max(my, bounds.minY), bounds.maxY);
  return { x, y, heading };
}

/** three.js camera y-rotation for a plan heading. */
export function cameraYaw(heading: number): number {
  return heading - Math.PI / 2;
}

export const WALK_KEYS: ReadonlySet<string> = new Set(["KeyW", "ArrowUp", "KeyS", "ArrowDown", "KeyA", "ArrowLeft", "KeyD", "ArrowRight"]);

/** Keys and buttons OR together; forward = fwd - back, turn = left - right. */
export function inputFromKeys(keys: ReadonlySet<string>, buttons: WalkButtons): WalkInput {
  const fwd = keys.has("KeyW") || keys.has("ArrowUp") || buttons.forward;
  const back = keys.has("KeyS") || keys.has("ArrowDown") || buttons.back;
  const left = keys.has("KeyA") || keys.has("ArrowLeft") || buttons.left;
  const right = keys.has("KeyD") || keys.has("ArrowRight") || buttons.right;
  return { forward: (Number(fwd) - Number(back)) as -1 | 0 | 1, turn: (Number(left) - Number(right)) as -1 | 0 | 1 };
}

const LIVING_WORDS = new Set(["living", "lounge", "hall", "family"]);
const STAIR_TYPES = new Set(["stairs", "staircase", "stair"]);

function freePointIn(room: Room, obstacles: readonly Box[]): Point | null {
  const c = polygonCentroid(room.polygon);
  if (pointInPolygon(c, room.polygon) && !hits(c, obstacles)) return c;
  const xs = room.polygon.map((p) => p[0]);
  const ys = room.polygon.map((p) => p[1]);
  const minX = Math.min(...xs);
  const minY = Math.min(...ys);
  const nx = Math.ceil((Math.max(...xs) - minX) / GRID_CELL_M);
  const ny = Math.ceil((Math.max(...ys) - minY) / GRID_CELL_M);
  let best: Point | null = null;
  let bestD = Infinity;
  for (let i = 0; i < nx; i++) {
    for (let j = 0; j < ny; j++) {
      const p: Point = [minX + GRID_CELL_M / 2 + i * GRID_CELL_M, minY + GRID_CELL_M / 2 + j * GRID_CELL_M];
      const d = Math.hypot(p[0] - c[0], p[1] - c[1]);
      if (d < bestD && pointInPolygon(p, room.polygon) && !hits(p, obstacles)) {
        best = p;
        bestD = d;
      }
    }
  }
  return best;
}

/**
 * Candidate order: living-type rooms (plan order), then stair rooms, then the rest by area
 * (largest first). Starts in the first candidate with a free point, facing north.
 */
export function walkStart(floor: Floor): WalkStart | null {
  const type = (r: Room) => r.type.trim().toLowerCase();
  const isLiving = (r: Room) => type(r).split(/[^a-z]+/).some((w) => LIVING_WORDS.has(w));
  const isStair = (r: Room) => STAIR_TYPES.has(type(r));
  const living = floor.rooms.filter(isLiving);
  const stairs = floor.rooms.filter((r) => !isLiving(r) && isStair(r));
  const rest = floor.rooms
    .filter((r) => !isLiving(r) && !isStair(r))
    .sort((a, b) => polygonArea(b.polygon) - polygonArea(a.polygon));
  const obstacles = walkObstacles(floor);
  for (const room of [...living, ...stairs, ...rest]) {
    const at = freePointIn(room, obstacles);
    if (at) return { roomId: room.id, at, heading: Math.PI / 2 };
  }
  return null;
}

/**
 * Grid flood fill over floorBounds (cell centres, 4-neighbour, open when not hit) from the open
 * cell nearest the start. A room is reached when a reached cell centre lies inside it.
 * opts.cell must be at most GRID_CELL_M so thin walls cannot be tunnelled through.
 */
export function reachableRooms(floor: Floor, opts: { radius?: number; cell?: number } = {}): Reachability {
  const radius = opts.radius ?? PLAYER_RADIUS_M;
  const cell = opts.cell ?? GRID_CELL_M;
  const all = floor.rooms.map((r) => r.id);
  const none: Reachability = { startRoomId: null, reached: [], unreachable: all };
  const start = walkStart(floor);
  if (!start) return none;
  const b = floorBounds(floor);
  const obstacles = walkObstacles(floor);
  const nx = Math.ceil((b.maxX - b.minX) / cell);
  const ny = Math.ceil((b.maxY - b.minY) / cell);
  if (nx <= 0 || ny <= 0) return none;
  const centre = (i: number, j: number): Point => [b.minX + cell / 2 + i * cell, b.minY + cell / 2 + j * cell];
  const open = new Uint8Array(nx * ny);
  for (let i = 0; i < nx; i++) for (let j = 0; j < ny; j++) open[i * ny + j] = hits(centre(i, j), obstacles, radius) ? 0 : 1;

  let si = -1;
  let sj = -1;
  let bestD = Infinity;
  for (let i = 0; i < nx; i++) {
    for (let j = 0; j < ny; j++) {
      if (!open[i * ny + j]) continue;
      const [x, y] = centre(i, j);
      const d = Math.hypot(x - start.at[0], y - start.at[1]);
      if (d < bestD) {
        bestD = d;
        si = i;
        sj = j;
      }
    }
  }
  if (si < 0) return none;

  const seen = new Uint8Array(nx * ny);
  const queue: number[] = [si * ny + sj];
  seen[si * ny + sj] = 1;
  const reachedCells: Point[] = [];
  for (let head = 0; head < queue.length; head++) {
    const idx = queue[head];
    const i = Math.floor(idx / ny);
    const j = idx % ny;
    reachedCells.push(centre(i, j));
    for (const [di, dj] of [[1, 0], [-1, 0], [0, 1], [0, -1]]) {
      const ni = i + di;
      const nj = j + dj;
      if (ni < 0 || nj < 0 || ni >= nx || nj >= ny) continue;
      const k = ni * ny + nj;
      if (open[k] && !seen[k]) {
        seen[k] = 1;
        queue.push(k);
      }
    }
  }
  const reached: string[] = [];
  const unreachable: string[] = [];
  for (const r of floor.rooms) {
    (reachedCells.some((c) => pointInPolygon(c, r.polygon)) ? reached : unreachable).push(r.id);
  }
  return { startRoomId: start.roomId, reached, unreachable };
}

/** "Can't walk into: Store, Toilet", or null when every room can be reached. */
export function unreachableNote(floor: Floor, r: Reachability): string | null {
  if (r.unreachable.length === 0) return null;
  const labels = r.unreachable.map((id) => {
    const room = floor.rooms.find((x) => x.id === id);
    return room ? roomLabel(room.type) : id;
  });
  return `Can't walk into: ${labels.join(", ")}`;
}
