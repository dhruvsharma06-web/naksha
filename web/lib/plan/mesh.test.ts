import { describe, expect, it } from "vitest";
import { boxPlacement, wallBoxes } from "./mesh";
import type { Opening, Wall } from "./types";

const wall: Wall = { id: "w", from: [0, 0], to: [6, 0], thickness: 0.23 };
const door: Opening = { id: "d", wall: "w", type: "door", offset: 1, width: 1, sill: 0, head: 2.1 };
const win: Opening = { id: "n", wall: "w", type: "window", offset: 4, width: 1.5, sill: 0.9, head: 2.1 };

const volume = (bs: ReturnType<typeof wallBoxes>) => bs.reduce((s, b) => s + (b.a1 - b.a0) * (b.z1 - b.z0), 0);

describe("wallBoxes", () => {
  it("a plain wall is one box", () => {
    expect(wallBoxes(wall, [], 3)).toEqual([{ a0: 0, a1: 6, z0: 0, z1: 3 }]);
  });

  it("cuts exactly the door and window holes", () => {
    const boxes = wallBoxes(wall, [win, door], 3);
    // full face 18 m^2 minus door 1 x 2.1 minus window 1.5 x 1.2
    expect(volume(boxes)).toBeCloseTo(18 - 2.1 - 1.8, 9);
    // door has no sill piece; window has a sill piece and a lintel
    expect(boxes.filter((b) => b.a0 === 1 && b.a1 === 2)).toEqual([{ a0: 1, a1: 2, z0: 2.1, z1: 3 }]);
    expect(boxes.filter((b) => b.a0 === 4)).toHaveLength(2);
  });

  it("ignores openings on other walls, clamps to the wall, and does not double-cut overlaps", () => {
    expect(wallBoxes(wall, [{ ...door, wall: "other" }], 3)).toHaveLength(1);
    const past = wallBoxes(wall, [{ ...door, offset: 5.5, width: 1 }], 3);
    expect(Math.max(...past.map((b) => b.a1))).toBe(6);
    const overlap = wallBoxes(wall, [door, { ...door, id: "d2", offset: 1.5 }], 3);
    expect(volume(overlap)).toBeCloseTo(18 - 1.5 * 2.1, 9);
  });

  it("zero-length wall or no height gives nothing", () => {
    expect(wallBoxes({ ...wall, to: [0, 0] }, [], 3)).toEqual([]);
    expect(wallBoxes(wall, [], 0)).toEqual([]);
  });
});

describe("boxPlacement", () => {
  it("centres the box on the wall and rotates with it", () => {
    const vertical: Wall = { id: "v", from: [2, 0], to: [2, 4], thickness: 0.2 };
    const p = boxPlacement(vertical, { a0: 1, a1: 3, z0: 0, z1: 3 });
    expect(p.cx).toBeCloseTo(2);
    expect(p.cy).toBeCloseTo(2);
    expect(p.length).toBe(2);
    expect(p.angle).toBeCloseTo(Math.PI / 2);
  });
});
