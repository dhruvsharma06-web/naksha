// plan_json types, written by hand to mirror contracts/plan.schema.json (the source of truth).
// The generated OpenAPI type for plan_json wrongly includes the schema's `$defs`, so it is not
// used here. lib/plan/schema.test.ts checks these types stay in step with the schema.

export type Point = [number, number];

export interface Room {
  id: string;
  type: string;
  polygon: Point[];
}

export interface Wall {
  id: string;
  from: Point;
  to: Point;
  thickness: number;
}

export type OpeningType = "door" | "window";

export interface Opening {
  id: string;
  wall: string;
  type: OpeningType;
  /** Distance in metres from wall.from to the near edge of the opening, along the wall. */
  offset: number;
  width: number;
  sill: number;
  head: number;
}

export interface Column {
  id: string;
  at: Point;
  /** [width along x, depth along y] in metres. */
  size: Point;
}

export interface Floor {
  level: number;
  rooms: Room[];
  walls: Wall[];
  openings: Opening[];
  columns: Column[];
}

export interface Plan {
  units: "m";
  floors: Floor[];
}

export type ElementKind = "room" | "wall" | "opening" | "column";
