import { describe, expect, it } from "vitest";
import {
  addFloor,
  addOpening,
  addRoom,
  blankDoc,
  EXTERIOR_WALL_M,
  fromPlan,
  generateWalls,
  INTERIOR_WALL_M,
  removeOpening,
  removeRoom,
  removeTopFloor,
  roomsBesideWall,
  setOpen,
  slug,
  toPlan,
  updateOpening,
  updateRoom,
} from "./editor";
import { floorStats, openingSegment, polygonArea } from "./geometry";
import { checkPlanShape } from "./validate";
import { loadFixture } from "./fixtures.test-helper";
import type { Plan } from "./types";

const twoBhk = loadFixture("plan_2bhk.json");
const villa = loadFixture("plan_g1_villa.json");

/** Two rooms imported at 1 cm precision with a shared 115 mm wall at x = 3.12, and an entrance. */
function offGrid(): Plan {
  return {
    units: "m",
    floors: [{
      level: 0,
      rooms: [
        { id: "a", type: "bedroom", polygon: [[0, 0], [3.12, 0], [3.12, 4], [0, 4]] },
        { id: "b", type: "living", polygon: [[3.12, 0], [6.12, 0], [6.12, 4], [3.12, 4]] },
      ],
      walls: [
        { id: "s", from: [0, 0], to: [6.12, 0], thickness: 0.23 },
        { id: "e", from: [6.12, 0], to: [6.12, 4], thickness: 0.23 },
        { id: "n", from: [6.12, 4], to: [0, 4], thickness: 0.23 },
        { id: "w", from: [0, 4], to: [0, 0], thickness: 0.23 },
        { id: "mid", from: [3.12, 0], to: [3.12, 4], thickness: 0.115 },
      ],
      openings: [{ id: "d0", wall: "s", type: "door", offset: 4, width: 1, sill: 0, head: 2.1 }],
      columns: [],
    }],
  };
}

/** Centre points of every opening, keyed by id, in plan coordinates. */
function openingCentres(plan: Plan): Map<string, [number, number]> {
  const out = new Map<string, [number, number]>();
  for (const f of plan.floors) {
    const walls = new Map(f.walls.map((w) => [w.id, w]));
    for (const o of f.openings) {
      const [a, b] = openingSegment(walls.get(o.wall)!, o);
      out.set(o.id, [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2]);
    }
  }
  return out;
}

describe("generateWalls", () => {
  it("two rooms side by side: shared edge is one interior wall, the rest exterior", () => {
    const walls = generateWalls(0, [
      { id: "a", type: "living", x: 0, y: 0, w: 4, d: 3 },
      { id: "b", type: "kitchen", x: 4, y: 0, w: 3, d: 3 },
    ]);
    // bottom and top runs merge across both rooms: 0..7
    const h = walls.filter((w) => w.from[1] === w.to[1]);
    expect(h.map((w) => [w.from, w.to])).toEqual([
      [[0, 0], [7, 0]],
      [[0, 3], [7, 3]],
    ]);
    const shared = walls.find((w) => w.from[0] === 4 && w.to[0] === 4)!;
    expect(shared.thickness).toBe(INTERIOR_WALL_M);
    expect(walls.filter((w) => w.thickness === EXTERIOR_WALL_M)).toHaveLength(4);
    expect(walls).toHaveLength(5);
  });

  it("a longer room against a shorter one splits the wall into interior and exterior parts", () => {
    const walls = generateWalls(0, [
      { id: "a", type: "living", x: 0, y: 0, w: 4, d: 5 },
      { id: "b", type: "toilet", x: 4, y: 0, w: 2, d: 2 },
    ]);
    const atX4 = walls.filter((w) => w.from[0] === 4 && w.to[0] === 4);
    expect(atX4.map((w) => [w.from[1], w.to[1], w.thickness])).toEqual([
      [0, 2, INTERIOR_WALL_M],
      [2, 5, EXTERIOR_WALL_M],
    ]);
  });

  it("ids are schema-safe even for negative coordinates", () => {
    const walls = generateWalls(1, [{ id: "a", type: "x", x: -2, y: -1, w: 2, d: 1 }]);
    for (const w of walls) expect(w.id).toMatch(/^[a-z][a-z0-9_-]*$/);
    expect(walls.some((w) => w.id.includes("m200"))).toBe(true);
  });

  it("matches the hand-drawn 2BHK walls: 10 walls, 74.2 m", () => {
    const res = fromPlan(twoBhk);
    if (!res.ok) throw new Error(res.reason);
    const walls = generateWalls(0, res.doc.floors[0].rooms);
    expect(walls).toHaveLength(10);
    expect(floorStats({ level: 0, rooms: [], walls, openings: [], columns: [] }).wallLengthM).toBeCloseTo(74.2, 6);
  });
});

describe("fixtures round-trip through the editor", () => {
  for (const [name, plan] of [["2BHK", twoBhk], ["villa", villa]] as const) {
    it(`${name}: same rooms, every opening in the same place, schema-valid, no issues`, () => {
      const res = fromPlan(plan);
      if (!res.ok) throw new Error(res.reason);
      const { plan: out, issues } = toPlan(res.doc);
      expect(issues).toEqual([]);
      expect(checkPlanShape(out).ok).toBe(true);
      for (const [i, f] of plan.floors.entries()) {
        const g = out.floors[i];
        expect(g.rooms.map((r) => [r.id, polygonArea(r.polygon)])).toEqual(f.rooms.map((r) => [r.id, polygonArea(r.polygon)]));
        expect(g.openings).toHaveLength(f.openings.length);
      }
      const before = openingCentres(plan);
      const after = openingCentres(out);
      for (const [id, [x, y]] of before) {
        expect(after.get(id)![0], id).toBeCloseTo(x, 6);
        expect(after.get(id)![1], id).toBeCloseTo(y, 6);
      }
    });
  }

  it("refuses level gaps, duplicate ids and four points that are not a rectangle", () => {
    const gap = structuredClone(villa);
    gap.floors[1].level = 2;
    const r1 = fromPlan(gap);
    expect(r1.ok).toBe(false);
    if (!r1.ok) expect(r1.reason).toContain("no gaps");

    const dup = structuredClone(twoBhk);
    dup.floors[0].walls[0].id = dup.floors[0].rooms[0].id;
    const r2 = fromPlan(dup);
    expect(r2.ok).toBe(false);
    if (!r2.ok) expect(r2.reason).toContain("used twice");

    const bowtie: Plan = { units: "m", floors: [{ level: 0, rooms: [{ id: "b", type: "x", polygon: [[0, 0], [4, 0], [0, 0], [4, 3]] }], walls: [], openings: [], columns: [] }] };
    expect(fromPlan(bowtie).ok).toBe(false);
  });

  it("refuses non-rectangular rooms with a reason", () => {
    const l: Plan = { units: "m", floors: [{ level: 0, rooms: [{ id: "l", type: "living", polygon: [[0, 0], [4, 0], [4, 2], [2, 2], [2, 4], [0, 4]] }], walls: [], openings: [], columns: [] }] };
    const res = fromPlan(l);
    expect(res.ok).toBe(false);
    if (!res.ok) expect(res.reason).toContain("rectangle");
  });
});

describe("open plan", () => {
  it("villa import finds the open edges: living-dining and living-stairs", () => {
    const res = fromPlan(villa);
    if (!res.ok) throw new Error(res.reason);
    expect(res.doc.floors[0].open).toEqual([
      ["g0_dining", "g0_living"],
      ["g0_living", "g0_stairs"],
    ]);
  });

  it("opening a shared wall removes it; closing puts it back", () => {
    let doc = addRoom(blankDoc(), 0, { type: "living", x: 0, y: 0, w: 4, d: 3 });
    doc = addRoom(doc, 0, { type: "dining", x: 4, y: 0, w: 3, d: 3 });
    const shared = () => toPlan(doc).plan.floors[0].walls.filter((w) => w.from[0] === 4 && w.to[0] === 4);
    expect(shared()).toHaveLength(1);
    expect(roomsBesideWall(doc.floors[0], shared()[0])).toEqual([["f0_dining1", "f0_living1"]]);
    doc = setOpen(doc, 0, "f0_living1", "f0_dining1", true);
    expect(shared()).toHaveLength(0);
    doc = setOpen(doc, 0, "f0_dining1", "f0_living1", false);
    expect(shared()).toHaveLength(1);
  });

  it("exterior walls have no rooms beside them, and removing a room drops its open pairs", () => {
    let doc = addRoom(blankDoc(), 0, { type: "living", x: 0, y: 0, w: 4, d: 3 });
    doc = addRoom(doc, 0, { type: "dining", x: 4, y: 0, w: 3, d: 3 });
    const outer = toPlan(doc).plan.floors[0].walls.find((w) => w.from[1] === 0)!;
    expect(roomsBesideWall(doc.floors[0], outer)).toEqual([]);
    doc = removeRoom(setOpen(doc, 0, "f0_living1", "f0_dining1", true), 0, "f0_dining1");
    expect(doc.floors[0].open).toEqual([]);
  });
});

describe("edits", () => {
  it("add, resize (snapped to 5 cm, min 0.6 m) and remove rooms with unique ids", () => {
    let doc = addRoom(blankDoc(), 0, { type: "Bed Room", x: 0, y: 0, w: 3.02, d: 4 });
    doc = addRoom(doc, 0, { type: "Bed Room", x: 3, y: 0, w: 3, d: 4 });
    const ids = doc.floors[0].rooms.map((r) => r.id);
    expect(ids).toEqual(["f0_bed_room1", "f0_bed_room2"]);
    expect(doc.floors[0].rooms[0].w).toBe(3);
    doc = updateRoom(doc, 0, ids[0], { w: 0.1 });
    expect(doc.floors[0].rooms[0].w).toBe(0.6);
    doc = removeRoom(doc, 0, ids[0]);
    expect(doc.floors[0].rooms.map((r) => r.id)).toEqual(["f0_bed_room2"]);
  });

  it("a door added on a wall lands centred on it and becomes a contract opening", () => {
    let doc = addRoom(blankDoc(), 0, { type: "living", x: 0, y: 0, w: 5, d: 4 });
    const bottom = toPlan(doc).plan.floors[0].walls.find((w) => w.from[1] === 0 && w.to[1] === 0)!;
    doc = addOpening(doc, 0, bottom, "door");
    const { plan, issues } = toPlan(doc);
    expect(issues).toEqual([]);
    expect(plan.floors[0].openings[0]).toMatchObject({ wall: bottom.id, type: "door", offset: 2.05, width: 0.9, sill: 0, head: 2.1 });
  });

  it("reports overlaps, openings left off a wall, overlapping openings and sill above head", () => {
    let doc = addRoom(blankDoc(), 0, { type: "living", x: 0, y: 0, w: 5, d: 4 });
    doc = addRoom(doc, 0, { type: "kitchen", x: 4, y: 0, w: 3, d: 4 });
    const issues1 = toPlan(doc).issues;
    expect(issues1.some((i) => i.message.startsWith("Rooms overlap by 4.00"))).toBe(true);

    doc = updateRoom(doc, 0, "f0_kitchen1", { x: 5 });
    const wall = toPlan(doc).plan.floors[0].walls.find((w) => w.from[1] === 0)!;
    doc = addOpening(doc, 0, wall, "window");
    doc = addOpening(doc, 0, wall, "door"); // same centre: overlaps the window
    doc = updateOpening(doc, 0, "f0_win1", { sill: 2.5 });
    const msgs = toPlan(doc).issues.map((i) => i.message);
    expect(msgs.some((m) => m.includes("sill must be below head"))).toBe(true);

    doc = updateOpening(doc, 0, "f0_win1", { sill: 0.9 });
    expect(toPlan(doc).issues.map((i) => i.message).some((m) => m.includes("overlaps"))).toBe(true);

    doc = removeOpening(doc, 0, "f0_d1");
    doc = updateOpening(doc, 0, "f0_win1", { at: [3, 2] }); // middle of the living room
    expect(toPlan(doc).issues[0].message).toContain("not on a wall");
  });

  it("editing one field of an imported off-grid room keeps its other measurements", () => {
    const r = fromPlan(offGrid());
    if (!r.ok) throw new Error(r.reason);
    const doc = updateRoom(r.doc, 0, "a", { type: "study" });
    expect(doc.floors[0].rooms[0]).toMatchObject({ type: "study", x: 0, w: 3.12 });
    const walls = toPlan(doc).plan.floors[0].walls.filter((w) => w.from[0] === 3.12 && w.to[0] === 3.12);
    expect(walls.map((w) => w.thickness)).toEqual([INTERIOR_WALL_M]);
    // the edited field itself is still snapped
    expect(updateRoom(doc, 0, "a", { w: 3.12 }).floors[0].rooms[0].w).toBe(3.1);
  });

  it("a door added on an off-grid wall stays on that wall", () => {
    const r = fromPlan(offGrid());
    if (!r.ok) throw new Error(r.reason);
    const wall = toPlan(r.doc).plan.floors[0].walls.find((w) => w.from[0] === 3.12 && w.to[0] === 3.12)!;
    const doc = addOpening(r.doc, 0, wall, "door");
    const { plan, issues } = toPlan(doc);
    expect(issues).toEqual([]);
    expect(plan.floors[0].openings.at(-1)).toMatchObject({ wall: wall.id, type: "door" });
  });

  it("an interior wall running past several rooms lists every pair beside it", () => {
    let doc = addRoom(blankDoc(), 0, { type: "living", x: 0, y: 0, w: 6, d: 3 });
    doc = addRoom(doc, 0, { type: "bedroom", x: 0, y: 3, w: 3, d: 3 });
    doc = addRoom(doc, 0, { type: "study", x: 3, y: 3, w: 3, d: 3 });
    const long = toPlan(doc).plan.floors[0].walls.find((w) => w.from[1] === 3 && w.to[1] === 3)!;
    expect(long.from[0]).toBe(0);
    expect(long.to[0]).toBe(6);
    const pairs = roomsBesideWall(doc.floors[0], long);
    expect(pairs).toEqual([["f0_bedroom1", "f0_living1"], ["f0_living1", "f0_study1"]]);
    doc = pairs.reduce((d, [a, b]) => setOpen(d, 0, a, b, true), doc);
    expect(toPlan(doc).plan.floors[0].walls.filter((w) => w.from[1] === 3 && w.to[1] === 3)).toEqual([]);
  });

  it("floors stay 0, 1, 2 and the ground floor cannot be removed", () => {
    let doc = addFloor(addFloor(blankDoc()));
    expect(doc.floors.map((f) => f.level)).toEqual([0, 1, 2]);
    doc = removeTopFloor(removeTopFloor(removeTopFloor(doc)));
    expect(doc.floors.map((f) => f.level)).toEqual([0]);
  });

  it("slug keeps ids inside the schema pattern", () => {
    expect(slug("Puja Room!")).toBe("puja_room");
    expect(slug("3rd")).toBe("x_3rd");
    expect(slug("")).toBe("x_item");
  });
});
