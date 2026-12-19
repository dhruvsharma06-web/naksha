"use client";

import { polygonArea, roomSize, wallLength } from "@/lib/plan/geometry";
import type { Plan } from "@/lib/plan/types";
import { roomLabel } from "@/lib/ui/rooms";

/** Exact measurements of the selected element. */
export function ElementDetails({ plan, id }: { plan: Plan; id: string }) {
  for (const f of plan.floors) {
    const room = f.rooms.find((r) => r.id === id);
    if (room) {
      const s = roomSize(room);
      return (
        <Details title={`${roomLabel(room.type)} (${id})`} rows={[
          ["Floor", String(f.level)],
          ["Size (bounding box, to wall centre-lines)", `${s.w.toFixed(2)} × ${s.d.toFixed(2)} m`],
          ["Area (to wall centre-lines)", `${polygonArea(room.polygon).toFixed(2)} m²`],
          ["Corners", room.polygon.map((p) => `(${p[0]}, ${p[1]})`).join(" ")],
        ]} />
      );
    }
    const wall = f.walls.find((w) => w.id === id);
    if (wall) {
      return (
        <Details title={`Wall ${id}`} rows={[
          ["Floor", String(f.level)],
          ["Length", `${wallLength(wall).toFixed(2)} m`],
          ["Thickness", `${(wall.thickness * 1000).toFixed(0)} mm`],
          ["From → to", `(${wall.from.join(", ")}) → (${wall.to.join(", ")})`],
          ["Openings", f.openings.filter((o) => o.wall === id).map((o) => o.id).join(", ") || "none"],
        ]} />
      );
    }
    const o = f.openings.find((x) => x.id === id);
    if (o) {
      return (
        <Details title={`${o.type === "door" ? "Door" : "Window"} ${id}`} rows={[
          ["Floor", String(f.level)],
          ["Wall", o.wall],
          ["Width", `${o.width.toFixed(2)} m`],
          ["Sill → head", `${o.sill.toFixed(2)} → ${o.head.toFixed(2)} m`],
          ["Offset from wall start", `${o.offset.toFixed(2)} m`],
        ]} />
      );
    }
    const c = f.columns.find((x) => x.id === id);
    if (c) {
      return (
        <Details title={`Column ${id}`} rows={[
          ["Floor", String(f.level)],
          ["Centre", `(${c.at.join(", ")})`],
          ["Size", `${(c.size[0] * 1000).toFixed(0)} × ${(c.size[1] * 1000).toFixed(0)} mm`],
        ]} />
      );
    }
  }
  return null;
}

function Details({ title, rows }: { title: string; rows: [string, string][] }) {
  return (
    <div className="rounded-md border border-blue-200 bg-blue-50 p-3 text-sm" data-testid="element-details">
      <p className="font-medium">{title}</p>
      <dl className="mt-2 grid grid-cols-[auto_1fr] gap-x-3 gap-y-1">
        {rows.map(([k, v]) => (
          <div key={k} className="contents">
            <dt className="text-stone-500">{k}</dt>
            <dd className="break-all">{v}</dd>
          </div>
        ))}
      </dl>
    </div>
  );
}
