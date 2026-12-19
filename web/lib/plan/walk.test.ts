import { describe, expect, it } from "vitest";
import { floorBounds } from "./geometry";
import { loadFixture } from "./fixtures.test-helper";
import type { Floor, Plan } from "./types";
import {
  cameraYaw,
  hits,
  inputFromKeys,
  isInnerDoor,
  openingSides,
  pointInPolygon,
  reachableRooms,
  slide,
  stepPose,
  unreachableNote,
  walkObstacles,
  walkStart,
  type WalkButtons,
} from "./walk";

const twoBhk = loadFixture<Plan>("plan_2bhk.json");
const villa = loadFixture<Plan>("plan_g1_villa.json");
const ground = twoBhk.floors[0];
const NO_BUTTONS: WalkButtons = { forward: false, back: false, left: false, right: false };

function clone(floor: Floor): Floor {
  return JSON.parse(JSON.stringify(floor)) as Floor;
}
const opening = (f: Floor, id: string) => f.openings.find((o) => o.id === id)!;

describe("reachability", () => {
  it("every room of both fixture plans is reachable", () => {
    for (const floor of [ground, villa.floors[0], villa.floors[1]]) {
      const r = reachableRooms(floor);
      expect(r.unreachable, `floor ${floor.level}`).toEqual([]);
      expect(r.reached).toEqual(floor.rooms.map((x) => x.id));
    }
    expect(ground.rooms).toHaveLength(7);
    expect(villa.floors[0].rooms).toHaveLength(7);
    expect(villa.floors[1].rooms).toHaveLength(6);
  });

  it("reports a room with no door", () => {
    const f = clone(ground);
    f.openings = f.openings.filter((o) => o.id !== "f0_d_store");
    expect(reachableRooms(f).unreachable).toEqual(["f0_store"]);
  });

  it("reports a room behind a too-narrow door", () => {
    const f = clone(ground);
    opening(f, "f0_d_toilet").width = 0.3;
    expect(reachableRooms(f).unreachable).toEqual(["f0_toilet"]);
  });

  it("a window is not a way in", () => {
    const f = clone(ground);
    const o = opening(f, "f0_d_store");
    o.type = "window";
    o.sill = 0.9;
    expect(reachableRooms(f).unreachable).toEqual(["f0_store"]);
  });

  it("an empty floor has no start", () => {
    const empty: Floor = { level: 0, rooms: [], walls: [], openings: [], columns: [] };
    expect(walkStart(empty)).toBeNull();
    expect(reachableRooms(empty)).toEqual({ startRoomId: null, reached: [], unreachable: [] });
  });
});

describe("doors and obstacles", () => {
  it("outside doors are closed", () => {
    expect(isInnerDoor(ground, opening(ground, "f0_d_entrance"))).toBe(false);
    expect(hits([2, 0], walkObstacles(ground))).toBe(true);
  });

  it("inner doors are open, with the right sides", () => {
    const door = opening(ground, "f0_d_kitchen");
    expect(isInnerDoor(ground, door)).toBe(true);
    expect(openingSides(ground, door).map((r) => r?.id)).toEqual(["f0_living", "f0_kitchen"]);
    expect(hits([5, 3.95], walkObstacles(ground))).toBe(false);
  });

  it("an opening on a missing wall has no sides", () => {
    const o = { ...opening(ground, "f0_d_kitchen"), wall: "ghost" };
    expect(openingSides(ground, o)).toEqual([null, null]);
  });

  it("windows block", () => {
    expect(hits([7.1, 0], walkObstacles(ground))).toBe(true);
  });

  it("a low step is passable, a high sill is not", () => {
    const low = clone(ground);
    opening(low, "f0_d_kitchen").sill = 0.15;
    expect(hits([5, 3.95], walkObstacles(low))).toBe(false);
    const high = clone(ground);
    opening(high, "f0_d_kitchen").sill = 0.5;
    expect(hits([5, 3.95], walkObstacles(high))).toBe(true);
  });

  it("point in polygon", () => {
    expect(pointInPolygon([1, 1], [[0, 0], [2, 0], [2, 2], [0, 2]])).toBe(true);
    expect(pointInPolygon([3, 1], [[0, 0], [2, 0], [2, 2], [0, 2]])).toBe(false);
  });
});

describe("movement", () => {
  const obstacles = walkObstacles(ground);
  const bounds = floorBounds(ground);
  const start = { x: 2.5, y: 2.5, heading: Math.PI / 2 };

  it("walls stop movement", () => {
    const [x, y] = slide([2.5, 4.5], [0, 1], obstacles);
    expect(x).toBeCloseTo(2.5, 6);
    expect(y).toBeCloseTo(4.7, 6);
  });

  it("movement slides along a wall", () => {
    const [x, y] = slide([2.5, 4.74], [0.5, 0.5], obstacles);
    expect(x).toBeCloseTo(3.0, 6);
    expect(y).toBeCloseTo(4.74, 6);
  });

  it("forward step moves 1.4 m/s", () => {
    const p = stepPose(start, { forward: 1, turn: 0 }, 0.05, obstacles, bounds);
    expect(p.x).toBeCloseTo(2.5, 6);
    expect(p.y).toBeCloseTo(2.57, 6);
    expect(p.heading).toBeCloseTo(Math.PI / 2, 6);
  });

  it("long frames are clamped", () => {
    const p = stepPose(start, { forward: 1, turn: 0 }, 5, obstacles, bounds);
    expect(p.y - 2.5).toBeCloseTo(0.14, 6);
  });

  it("negative time does nothing", () => {
    expect(stepPose(start, { forward: 1, turn: 1 }, -1, obstacles, bounds)).toEqual(start);
  });

  it("turning", () => {
    const p = stepPose(start, { forward: 0, turn: 1 }, 0.05, obstacles, bounds);
    expect(p.heading).toBeCloseTo(Math.PI / 2 + 0.09, 6);
  });

  it("camera yaw", () => {
    expect(cameraYaw(Math.PI / 2)).toBeCloseTo(0, 9);
    expect(cameraYaw(0)).toBeCloseTo(-Math.PI / 2, 9);
  });

  it("keys and buttons combine", () => {
    expect(inputFromKeys(new Set(["KeyW"]), NO_BUTTONS)).toEqual({ forward: 1, turn: 0 });
    expect(inputFromKeys(new Set(["ArrowUp", "ArrowDown"]), NO_BUTTONS)).toEqual({ forward: 0, turn: 0 });
    expect(inputFromKeys(new Set(["KeyA"]), NO_BUTTONS)).toEqual({ forward: 0, turn: 1 });
    expect(inputFromKeys(new Set(), { ...NO_BUTTONS, right: true })).toEqual({ forward: 0, turn: -1 });
  });
});

describe("start and note", () => {
  it("start rooms for both fixtures", () => {
    expect(walkStart(ground)).toEqual({ roomId: "f0_living", at: [2.5, 2.5], heading: Math.PI / 2 });
    expect(walkStart(villa.floors[1])).toEqual({ roomId: "g1_lounge", at: [3, 3], heading: Math.PI / 2 });
  });

  it("start avoids a blocked centroid", () => {
    const f = clone(ground);
    f.columns.push({ id: "blocker", at: [2.5, 2.5], size: [1, 1] });
    const s = walkStart(f)!;
    expect(s.roomId).toBe("f0_living");
    expect(s.at).not.toEqual([2.5, 2.5]);
    expect(pointInPolygon(s.at, f.rooms[0].polygon)).toBe(true);
    expect(hits(s.at, walkObstacles(f))).toBe(false);
  });

  it("unreachable note text", () => {
    const r = { startRoomId: "f0_living", reached: [], unreachable: ["f0_store", "f0_toilet"] };
    expect(unreachableNote(ground, r)).toBe("Can't walk into: Store, Toilet");
    expect(unreachableNote(ground, { ...r, unreachable: [] })).toBeNull();
  });
});
