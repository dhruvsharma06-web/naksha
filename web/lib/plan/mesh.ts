// Splits a wall into solid boxes around its openings, for the 3D view.
// A wall of length L and height H with openings becomes:
// - full-height pieces between openings,
// - for each opening, a piece below the sill (windows) and a piece above the head (lintel).
// Pure maths, so it is unit-tested; the 3D component only turns boxes into meshes.

import { wallDirection, wallLength } from "./geometry";
import type { Opening, Wall } from "./types";

export interface WallBox {
  /** Distance along the wall from wall.from, metres. */
  a0: number;
  a1: number;
  /** Height above the floor, metres. */
  z0: number;
  z1: number;
}

const MIN_PIECE = 1e-4;

export function wallBoxes(wall: Wall, openings: readonly Opening[], height: number): WallBox[] {
  const length = wallLength(wall);
  if (length < MIN_PIECE || height <= 0) return [];
  const own = openings
    .filter((o) => o.wall === wall.id)
    .map((o) => ({
      a0: Math.max(0, o.offset),
      a1: Math.min(length, o.offset + o.width),
      sill: Math.max(0, Math.min(o.sill, height)),
      head: Math.max(0, Math.min(o.head, height)),
    }))
    .filter((o) => o.a1 - o.a0 > MIN_PIECE)
    .sort((x, y) => x.a0 - y.a0);

  const boxes: WallBox[] = [];
  const push = (a0: number, a1: number, z0: number, z1: number) => {
    if (a1 - a0 > MIN_PIECE && z1 - z0 > MIN_PIECE) boxes.push({ a0, a1, z0, z1 });
  };

  let cursor = 0;
  for (const o of own) {
    // Overlapping openings are a validator error; draw them without double-cutting.
    const start = Math.max(o.a0, cursor);
    push(cursor, start, 0, height);
    push(start, o.a1, 0, o.sill);
    push(start, o.a1, o.head, height);
    cursor = Math.max(cursor, o.a1);
  }
  push(cursor, length, 0, height);
  return boxes;
}

/** Centre (plan x, plan y), length along the wall and rotation angle (radians) of a box. */
export function boxPlacement(wall: Wall, box: WallBox): { cx: number; cy: number; length: number; angle: number } {
  const [ux, uy] = wallDirection(wall);
  const mid = (box.a0 + box.a1) / 2;
  return {
    cx: wall.from[0] + ux * mid,
    cy: wall.from[1] + uy * mid,
    length: box.a1 - box.a0,
    angle: Math.atan2(uy, ux),
  };
}
