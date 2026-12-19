import { describe, expect, it } from "vitest";
import {
  elementAnchor,
  floorBounds,
  floorStats,
  indexElements,
  openingFitsWall,
  openingSegment,
  planBounds,
  polygonArea,
  polygonCentroid,
  roomSize,
  signedArea,
  snap,
  wallLength,
  wallNormal,
  wallOutline,
} from "./geometry";
import { loadFixture } from "./fixtures.test-helper";
import type { Opening, Point, Wall } from "./types";

const twoBhk = loadFixture("plan_2bhk.json");
const villa = loadFixture("plan_g1_villa.json");

describe("polygons", () => {
  const square: Point[] = [[0, 0], [4, 0], [4, 3], [0, 3]];

  it("area is the same in either winding", () => {
    expect(polygonArea(square)).toBe(12);
    expect(polygonArea([...square].reverse())).toBe(12);
    expect(signedArea(square)).toBe(12);
    expect(signedArea([...square].reverse())).toBe(-12);
  });

  it("centroid of a rectangle is its middle; L-shape centroid is area-weighted", () => {
    expect(polygonCentroid(square)).toEqual([2, 1.5]);
    const l: Point[] = [[0, 0], [2, 0], [2, 2], [1, 2], [1, 3], [0, 3]];
    // L = 2x2 square (centroid 1,1) + 1x1 square on top-left (centroid 0.5,2.5): area 5
    const [cx, cy] = polygonCentroid(l);
    expect(cx).toBeCloseTo((4 * 1 + 1 * 0.5) / 5);
    expect(cy).toBeCloseTo((4 * 1 + 1 * 2.5) / 5);
  });

  it("degenerate polygon falls back to the vertex average", () => {
    expect(polygonCentroid([[0, 0], [2, 0], [4, 0]])).toEqual([2, 0]);
  });

  it("room size is the bounding box", () => {
    expect(roomSize({ id: "r", type: "x", polygon: square })).toEqual({ w: 4, d: 3 });
  });
});

describe("walls and openings", () => {
  const wall: Wall = { id: "w", from: [0, 0], to: [0, 5], thickness: 0.2 };
  const door: Opening = { id: "d", wall: "w", type: "door", offset: 1, width: 0.9, sill: 0, head: 2.1 };

  it("length, normal and outline", () => {
    expect(wallLength(wall)).toBe(5);
    expect(wallNormal(wall)).toEqual([-1, 0]);
    expect(wallOutline(wall)).toEqual([[-0.1, 0], [-0.1, 5], [0.1, 5], [0.1, 0]]);
  });

  it("opening offset is measured from wall.from to the near edge", () => {
    const [a, b] = openingSegment(wall, door);
    expect(a).toEqual([0, 1]);
    expect(b[0]).toBe(0);
    expect(b[1]).toBeCloseTo(1.9);
  });

  it("opening must fit inside the wall", () => {
    expect(openingFitsWall(wall, door)).toBe(true);
    expect(openingFitsWall(wall, { ...door, offset: 4.5 })).toBe(false);
    expect(openingFitsWall(wall, { ...door, offset: 4.1 })).toBe(true); // ends exactly at 5.0
  });

  it("every opening in both fixtures fits its wall", () => {
    for (const plan of [twoBhk, villa]) {
      for (const f of plan.floors) {
        const walls = new Map(f.walls.map((w) => [w.id, w]));
        for (const o of f.openings) expect(openingFitsWall(walls.get(o.wall)!, o), o.id).toBe(true);
      }
    }
  });
});

describe("fixture stats (hand-computed)", () => {
  it("2BHK: rooms tile the 9 x 11 m footprint", () => {
    const s = floorStats(twoBhk.floors[0]);
    expect(s.rooms).toBe(7);
    // 25 + 20 + 10.8 + 19.2 + 4.48 + 3.2 + 16.32
    expect(s.roomAreaM2).toBeCloseTo(99, 6);
    // outer 40 + 5 + 9 + 9 + 4.8 + 4.8 + 1.6
    expect(s.wallLengthM).toBeCloseTo(74.2, 6);
    expect(s.doors).toBe(7);
    expect(s.windows).toBe(4);
    expect(s.columns).toBe(10);
  });

  it("villa: both floors cover 10 x 12 m", () => {
    expect(floorStats(villa.floors[0]).roomAreaM2).toBeCloseTo(120, 6);
    expect(floorStats(villa.floors[1]).roomAreaM2).toBeCloseTo(120, 6);
  });

  it("bounds include wall thickness and columns", () => {
    const b = floorBounds(twoBhk.floors[0]);
    expect(b.minX).toBeCloseTo(-0.115); // half of the 0.23 m outer wall
    expect(b.maxX).toBeCloseTo(9.115);
    expect(b.minY).toBeCloseTo(-0.19); // column depth 0.38 / 2
    expect(b.maxY).toBeCloseTo(11.19);
    expect(planBounds({ units: "m", floors: [] })).toEqual({ minX: 0, minY: 0, maxX: 0, maxY: 0 });
  });

  it("element index knows every id, its kind and floor", () => {
    const idx = indexElements(villa);
    expect(idx.get("g1_stairs")).toEqual({ id: "g1_stairs", kind: "room", level: 1 });
    expect(idx.get("g0_d_entrance")).toEqual({ id: "g0_d_entrance", kind: "opening", level: 0 });
    expect(idx.get("g0_w_s")?.kind).toBe("wall");
    expect(idx.get("g1_c11")?.kind).toBe("column");
    const total = villa.floors.reduce(
      (n, f) => n + f.rooms.length + f.walls.length + f.openings.length + f.columns.length,
      0,
    );
    expect(idx.size).toBe(total);
  });
});

describe("snap", () => {
  it("snaps to 5 cm and trims float noise", () => {
    expect(snap(1.234)).toBe(1.25);
    expect(snap(0.1 + 0.2)).toBe(0.3);
    expect(snap(-0.026)).toBe(-0.05);
    expect(snap(2.4, 0.5)).toBe(2.5);
  });
});

describe("elementAnchor", () => {
  const floor = twoBhk.floors[0];

  it("elementAnchor for room, wall, door, column, unknown", () => {
    const near = (p: Point | null, e: Point) => {
      expect(p).not.toBeNull();
      expect(p![0]).toBeCloseTo(e[0], 6);
      expect(p![1]).toBeCloseTo(e[1], 6);
    };
    near(elementAnchor(floor, "f0_living"), [2.5, 2.5]);
    near(elementAnchor(floor, "f0_w_s"), [4.5, 0]);
    near(elementAnchor(floor, "f0_d_toilet"), [4.675, 6.2]);
    near(elementAnchor(floor, "f0_c4"), [5, 5]);
    expect(elementAnchor(floor, "nope")).toBeNull();
  });

  it("elementAnchor is null for an opening on a missing wall", () => {
    const broken = { ...floor, openings: [{ id: "x", wall: "ghost", type: "door" as const, offset: 0, width: 1, sill: 0, head: 2.1 }] };
    expect(elementAnchor(broken, "x")).toBeNull();
  });
});
