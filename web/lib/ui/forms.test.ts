import { describe, expect, it } from "vitest";
import { checkBrief, checkPlot, feetToMetres, groupByStage, rectanglePlot, stageLabel } from "./forms";

describe("plot form", () => {
  const ok = { widthM: 9.144, depthM: 12.192, facing: "E" as const, roadSides: ["E" as const, "E" as const] };

  it("valid 30 x 40 ft plot builds a closed GeoJSON ring", () => {
    expect(checkPlot(ok)).toEqual({});
    const p = rectanglePlot(ok);
    const ring = p.polygon_geojson.coordinates[0];
    expect(ring[0]).toEqual(ring[ring.length - 1]);
    expect(ring).toHaveLength(5);
    expect(p.road_sides).toEqual(["E"]); // duplicates removed
  });

  it("rejects tiny, huge or non-numeric sizes and no road side", () => {
    const e = checkPlot({ widthM: 2, depthM: NaN, facing: "E", roadSides: [] });
    expect(Object.keys(e).sort()).toEqual(["depthM", "roadSides", "widthM"]);
    expect(checkPlot({ ...ok, widthM: 500 }).widthM).toBe("At most 200 m");
  });

  it("feet to metres", () => {
    expect(feetToMetres(30)).toBe(9.144);
    expect(feetToMetres(40)).toBe(12.192);
  });
});

describe("brief", () => {
  it("needs some words and a sane length", () => {
    expect(checkBrief("3BHK")).toBeDefined();
    expect(checkBrief("3BHK east facing on a 30 x 40 plot with a puja room")).toBeUndefined();
    expect(checkBrief("x".repeat(4001))).toBeDefined();
  });
});

describe("groupByStage", () => {
  it("keeps stage order and item order", () => {
    const g = groupByStage([
      { item: "a", unit: "m3", quantity: 1, stage: "foundation" },
      { item: "b", unit: "m3", quantity: 2, stage: "superstructure" },
      { item: "c", unit: "m2", quantity: 3, stage: "foundation" },
    ]);
    expect(g.map(([s]) => s)).toEqual(["foundation", "superstructure"]);
    expect(g[0][1].map((i) => i.item)).toEqual(["a", "c"]);
  });
});

describe("stageLabel", () => {
  it("names the stages the cost agent sends", () => {
    expect(stageLabel("doors_windows")).toBe("Doors and windows");
    expect(stageLabel("masonry")).toBe("Masonry");
    expect(stageLabel("site_clearing")).toBe("Site clearing");
  });
});
