// Pure helpers behind the forms and tables, kept out of components so they are unit-tested.

import type { BoqItem, Facing, PlotInput } from "../api/client";
import { FACINGS } from "../api/client";

export const BRIEF_MAX_CHARS = 4000; // proposed limit, docs/contract-change-requests.md CR-4

/** Groups BOQ lines by construction stage, keeping the order the API sends. */
export function groupByStage(items: BoqItem[]): [string, BoqItem[]][] {
  const groups = new Map<string, BoqItem[]>();
  for (const it of items) groups.set(it.stage, [...(groups.get(it.stage) ?? []), it]);
  return [...groups.entries()];
}

const STAGE_LABELS: Record<string, string> = { doors_windows: "Doors and windows" };

/** Heading for a BOQ stage id: "doors_windows" -> "Doors and windows", "masonry" -> "Masonry". */
export function stageLabel(stage: string): string {
  const words = STAGE_LABELS[stage] ?? stage.replace(/_/g, " ");
  return words.charAt(0).toUpperCase() + words.slice(1);
}

export interface PlotForm {
  widthM: number;
  depthM: number;
  facing: Facing;
  roadSides: Facing[];
}

export type PlotErrors = Partial<Record<"widthM" | "depthM" | "facing" | "roadSides", string>>;

export function checkPlot(f: PlotForm): PlotErrors {
  const e: PlotErrors = {};
  const size = (v: number) => (!Number.isFinite(v) || v < 3 ? "At least 3 m" : v > 200 ? "At most 200 m" : undefined);
  const w = size(f.widthM);
  const d = size(f.depthM);
  if (w) e.widthM = w;
  if (d) e.depthM = d;
  if (!FACINGS.includes(f.facing)) e.facing = "Pick a direction";
  if (f.roadSides.length === 0) e.roadSides = "Pick at least one road side";
  return e;
}

/**
 * Rectangular plot as a GeoJSON Polygon in local metres: x along the width (east),
 * y along the depth (north), ring closed by repeating the first point.
 */
export function rectanglePlot(f: PlotForm): PlotInput {
  const { widthM: w, depthM: d } = f;
  return {
    polygon_geojson: { type: "Polygon", coordinates: [[[0, 0], [w, 0], [w, d], [0, d], [0, 0]]] },
    facing: f.facing,
    road_sides: [...new Set(f.roadSides)],
  };
}

/** Feet to metres for users who measure plots in feet (common in India: "30 x 40"). */
export function feetToMetres(ft: number): number {
  return Math.round(ft * 0.3048 * 1000) / 1000;
}

export function checkBrief(text: string): string | undefined {
  const t = text.trim();
  if (t.length < 10) return "Describe the house in at least a few words";
  if (t.length > BRIEF_MAX_CHARS) return `Keep it under ${BRIEF_MAX_CHARS} characters`;
  return undefined;
}
