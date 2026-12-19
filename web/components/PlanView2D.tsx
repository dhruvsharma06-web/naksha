"use client";

// 2D floor plan drawn in SVG, in metres. North is up (plan +y), so y is flipped for the screen.
// Click a room, wall, door or window to select it; ids in `highlight` are drawn in red
// (used for findings and deviations).
// Rooms are drawn to wall centre-lines, so the room sizes and areas shown are centre-line
// values; the clear room is smaller by half of each bounding wall.

import { useMemo } from "react";
import {
  elementAnchor,
  floorBounds,
  openingSegment,
  polygonArea,
  polygonCentroid,
  roomSize,
  wallDirection,
  wallNormal,
  wallOutline,
} from "@/lib/plan/geometry";
import type { Floor, Point } from "@/lib/plan/types";
import { DEVIATION_SEVERITY, type DeviationSeverity } from "@/lib/ui/deviations";
import { roomColour, roomLabel } from "@/lib/ui/rooms";

const PAD = 1.2; // metres of margin around the drawing for dimension lines
const HIGHLIGHT = "#dc2626";
const SELECT = "#2563eb";

export interface PlanView2DProps {
  floor: Floor;
  highlight?: ReadonlySet<string>;
  selected?: string | null;
  /** Elements with an open site deviation -> worst severity; drawn as an orange marker. */
  marks?: ReadonlyMap<string, DeviationSeverity>;
  onSelect?: (id: string | null) => void;
  className?: string;
}

export function PlanView2D({ floor, highlight, selected, marks, onSelect, className }: PlanView2DProps) {
  const b = useMemo(() => floorBounds(floor), [floor]);
  const empty = !(b.minX <= b.maxX);
  const minX = empty ? 0 : b.minX;
  const maxX = empty ? 1 : b.maxX;
  const minY = empty ? 0 : b.minY;
  const maxY = empty ? 1 : b.maxY;
  const width = maxX - minX + 2 * PAD;
  const height = maxY - minY + 2 * PAD;

  // plan (x, y) -> svg (x, y) with north up
  const P = ([x, y]: Point): Point => [x - minX + PAD, maxY - y + PAD];
  const pts = (ps: Point[]) => ps.map((p) => P(p).join(",")).join(" ");
  const walls = new Map(floor.walls.map((w) => [w.id, w]));

  const stroke = (id: string, normal: string) =>
    id === selected ? SELECT : highlight?.has(id) ? HIGHLIGHT : normal;
  const pick = (id: string) => (e: React.MouseEvent) => {
    e.stopPropagation();
    onSelect?.(id === selected ? null : id);
  };

  return (
    <svg
      viewBox={`0 0 ${width} ${height}`}
      className={className}
      role="img"
      aria-label={`Floor ${floor.level} plan`}
      onClick={() => onSelect?.(null)}
      style={{ fontFamily: "ui-sans-serif, system-ui" }}
    >
      <rect x={0} y={0} width={width} height={height} fill="#fafaf9" />

      {/* rooms */}
      {floor.rooms.map((r) => {
        const [cx, cy] = P(polygonCentroid(r.polygon));
        const s = roomSize(r);
        const hot = highlight?.has(r.id) || r.id === selected;
        // shrink labels in narrow rooms (a 1.6 m toilet) so they stay inside the walls
        const k = Math.max(0.45, Math.min(1, (s.w - 0.3) / 3));
        return (
          <g key={r.id} data-element-id={r.id} onClick={pick(r.id)} className="cursor-pointer">
            <polygon
              points={pts(r.polygon)}
              fill={roomColour(r.type)}
              fillOpacity={hot ? 0.95 : 0.7}
              stroke={stroke(r.id, "none")}
              strokeWidth={hot ? 0.08 : 0}
            />
            <text x={cx} y={cy - 0.25 * k} fontSize={0.34 * k} textAnchor="middle" fontWeight={600} fill="#1c1917" pointerEvents="none">
              {roomLabel(r.type)}
            </text>
            <text x={cx} y={cy + 0.15 * k} fontSize={0.26 * k} textAnchor="middle" fill="#44403c" pointerEvents="none">
              {s.w.toFixed(2)} × {s.d.toFixed(2)} m
            </text>
            <text x={cx} y={cy + 0.5 * k} fontSize={0.24 * k} textAnchor="middle" fill="#57534e" pointerEvents="none">
              {polygonArea(r.polygon).toFixed(1)} m²
            </text>
          </g>
        );
      })}

      {/* walls */}
      {floor.walls.map((w) => (
        <polygon
          key={w.id}
          data-element-id={w.id}
          points={pts(wallOutline(w))}
          fill={stroke(w.id, "#292524")}
          onClick={pick(w.id)}
          className="cursor-pointer"
        />
      ))}

      {/* openings: clear the wall, then draw a door swing or a window */}
      {floor.openings.map((o) => {
        const w = walls.get(o.wall);
        if (!w) return null;
        const seg = openingSegment(w, o);
        const [a, c] = seg.map(P);
        const colour = stroke(o.id, o.type === "door" ? "#78350f" : "#0369a1");
        const [ux, uy] = wallDirection(w);
        const [nx, ny] = wallNormal(w);
        let leaf: React.ReactNode = null;
        if (o.type === "door") {
          // hinge at the near edge, leaf open 90 degrees to the normal side
          const hinge: Point = [w.from[0] + ux * o.offset, w.from[1] + uy * o.offset];
          const tip = P([hinge[0] + nx * o.width, hinge[1] + ny * o.width]);
          const h = P(hinge);
          // the arc runs from the open leaf back to the far edge: clockwise in plan, which is
          // anticlockwise on the y-flipped screen (SVG sweep flag 0)
          leaf = (
            <>
              <line x1={h[0]} y1={h[1]} x2={tip[0]} y2={tip[1]} stroke={colour} strokeWidth={0.04} />
              <path d={`M ${tip[0]} ${tip[1]} A ${o.width} ${o.width} 0 0 0 ${c[0]} ${c[1]}`} fill="none" stroke={colour} strokeWidth={0.025} strokeDasharray="0.08 0.06" />
            </>
          );
        } else {
          leaf = <line x1={a[0]} y1={a[1]} x2={c[0]} y2={c[1]} stroke={colour} strokeWidth={0.07} />;
        }
        return (
          <g key={o.id} data-element-id={o.id} onClick={pick(o.id)} className="cursor-pointer">
            <line x1={a[0]} y1={a[1]} x2={c[0]} y2={c[1]} stroke="#fafaf9" strokeWidth={w.thickness + 0.03} />
            {leaf}
            {/* wide invisible hit line so a thin door or window is easy to tap */}
            <polygon
              data-hit
              points={pts(wallOutline({ id: o.id, from: seg[0], to: seg[1], thickness: Math.max(0.5, w.thickness * 2) }))}
              fill="transparent"
            />
            <title>{`${o.type} ${o.id}: ${o.width.toFixed(2)} m wide, ${o.sill.toFixed(2)}–${o.head.toFixed(2)} m high`}</title>
          </g>
        );
      })}

      {/* columns */}
      {floor.columns.map((c) => {
        const [x, y] = P([c.at[0] - c.size[0] / 2, c.at[1] + c.size[1] / 2]);
        return (
          <rect
            key={c.id}
            data-element-id={c.id}
            x={x}
            y={y}
            width={c.size[0]}
            height={c.size[1]}
            fill={stroke(c.id, "#57534e")}
            onClick={pick(c.id)}
            className="cursor-pointer"
          />
        );
      })}

      {/* open site deviations: visual only, so clicks still reach the element underneath */}
      {marks &&
        [...marks].map(([id, sev]) => {
          const at = elementAnchor(floor, id);
          if (!at) return null;
          const [x, y] = P(at);
          return (
            <g key={`mark-${id}`} data-deviation-marker={id} pointerEvents="none" transform={`translate(${x} ${y})`}>
              <circle r={0.22} fill="#ea580c" stroke="#fff" strokeWidth={0.04} />
              <text y={0.1} fontSize={0.3} textAnchor="middle" fontWeight={700} fill="#fff">
                !
              </text>
              <title>{`Open site deviation: ${DEVIATION_SEVERITY[sev].label}`}</title>
            </g>
          );
        })}

      {/* overall dimensions */}
      {!empty && (
        <g stroke="#78716c" strokeWidth={0.02} fill="#57534e" fontSize={0.3}>
          <line x1={PAD} y1={height - PAD / 2} x2={width - PAD} y2={height - PAD / 2} />
          <text x={width / 2} y={height - PAD / 2 - 0.1} textAnchor="middle" stroke="none">
            {(maxX - minX).toFixed(2)} m
          </text>
          <line x1={PAD / 2} y1={PAD} x2={PAD / 2} y2={height - PAD} />
          <text x={PAD / 2 - 0.1} y={height / 2} textAnchor="middle" stroke="none" transform={`rotate(-90 ${PAD / 2 - 0.1} ${height / 2})`}>
            {(maxY - minY).toFixed(2)} m
          </text>
        </g>
      )}

      {/* rooms are drawn to wall centre-lines: say so next to their size labels */}
      <text x={0.15} y={0.4} fontSize={0.22} fill="#78716c" data-testid="centre-line-note">
        Room sizes to wall centre-lines
      </text>

      {/* north arrow */}
      <g transform={`translate(${width - 0.6} 0.9)`}>
        <path d="M 0 -0.5 L 0.2 0.2 L 0 0.08 L -0.2 0.2 Z" fill="#1c1917" />
        <text y={-0.58} fontSize={0.28} textAnchor="middle" fontWeight={700}>N</text>
      </g>
    </svg>
  );
}
