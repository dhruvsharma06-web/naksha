"use client";

// 3D view of the plan: walls extruded to storey height with door and window holes cut out
// (lib/plan/mesh.ts), a floor slab per room, columns, and floors stacked by level.
// Axes: plan x -> three x, plan y -> three -z (north is away from the camera), height -> y.

import { Canvas } from "@react-three/fiber";
import { OrbitControls } from "@react-three/drei";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import * as THREE from "three";
import { elementAnchor, planBounds, STOREY_HEIGHT_M } from "@/lib/plan/geometry";
import { boxPlacement, wallBoxes } from "@/lib/plan/mesh";
import type { Floor, Plan } from "@/lib/plan/types";
import { WalkControls } from "@/components/walk/WalkControls";
import { WalkPad } from "@/components/walk/WalkPad";
import {
  EYE_HEIGHT_M,
  reachableRooms,
  unreachableNote,
  walkStart,
  WALK_KEYS,
  type Pose,
  type WalkButtons,
} from "@/lib/plan/walk";
import { roomColour, roomLabel } from "@/lib/ui/rooms";
import { userMessage } from "@/lib/ui/safe";

export const SLAB_M = 0.12;
const HIGHLIGHT = "#ef4444";
const FLAGGED = "#f97316";

export interface House3DProps {
  plan: Plan;
  /** Floors above this level are hidden, so the user can look inside a lower floor. */
  upToLevel?: number;
  highlight?: ReadonlySet<string>;
  /** Elements with an open site deviation: tinted orange and given a marker. */
  flagged?: ReadonlySet<string>;
  /** File name for the .glb download; the download button is hidden when it is not set. */
  exportName?: string;
  /**
   * Sends the exported .glb to Site Watch (live mode only) and resolves when it is saved. The
   * "Send to Site Watch" button is shown only when this is set.
   */
  onSaveModel?: (model: Blob) => Promise<void>;
  onSelect?: (id: string | null) => void;
  className?: string;
}

function FloorMesh({
  floor,
  highlight,
  flagged,
  onSelect,
}: {
  floor: Floor;
  highlight?: ReadonlySet<string>;
  flagged?: ReadonlySet<string>;
  onSelect?: (id: string) => void;
}) {
  // red highlight first, then orange flagged, then the normal colour
  const tint = (hot: boolean | undefined, flag: boolean | undefined, normal: string) => (hot ? HIGHLIGHT : flag ? FLAGGED : normal);
  const base = floor.level * STOREY_HEIGHT_M;
  const wallHeight = STOREY_HEIGHT_M - SLAB_M;

  const roomShapes = useMemo(
    () =>
      floor.rooms.map((r) => {
        const shape = new THREE.Shape(r.polygon.map(([x, y]) => new THREE.Vector2(x, y)));
        return { room: r, geometry: new THREE.ShapeGeometry(shape) };
      }),
    [floor.rooms],
  );
  // free GPU memory when the floor changes or the view closes
  useEffect(() => () => roomShapes.forEach((r) => r.geometry.dispose()), [roomShapes]);

  return (
    <group position={[0, base, 0]} name={`floor-${floor.level}`}>
      {roomShapes.map(({ room, geometry }) => (
        // ShapeGeometry is in the x/y plane; rotate it flat so plan y maps to -z.
        <mesh
          key={room.id}
          name={room.id}
          userData={{ element_id: room.id, kind: "room", type: room.type }}
          geometry={geometry}
          rotation={[-Math.PI / 2, 0, 0]}
          position={[0, SLAB_M + 0.005, 0]}
          onClick={(e) => {
            e.stopPropagation();
            onSelect?.(room.id);
          }}
        >
          <meshStandardMaterial color={tint(highlight?.has(room.id), flagged?.has(room.id), roomColour(room.type))} side={THREE.DoubleSide} />
        </mesh>
      ))}

      {floor.walls.map((w) => {
        const hot = highlight?.has(w.id) || floor.openings.some((o) => o.wall === w.id && highlight?.has(o.id));
        const flag = flagged?.has(w.id) || floor.openings.some((o) => o.wall === w.id && flagged?.has(o.id));
        return wallBoxes(w, floor.openings, wallHeight).map((box, i) => {
          const p = boxPlacement(w, box);
          return (
            <mesh
              key={`${w.id}-${i}`}
              name={w.id}
              userData={{ element_id: w.id, kind: "wall" }}
              position={[p.cx, SLAB_M + (box.z0 + box.z1) / 2, -p.cy]}
              rotation={[0, p.angle, 0]}
              castShadow
              onClick={(e) => {
                e.stopPropagation();
                onSelect?.(w.id);
              }}
            >
              <boxGeometry args={[p.length, box.z1 - box.z0, w.thickness]} />
              <meshStandardMaterial color={tint(hot, flag, "#f5f5f4")} />
            </mesh>
          );
        });
      })}

      {floor.columns.map((c) => (
        <mesh key={c.id} name={c.id} userData={{ element_id: c.id, kind: "column" }} position={[c.at[0], SLAB_M + wallHeight / 2, -c.at[1]]}>
          <boxGeometry args={[c.size[0] + 0.01, wallHeight, c.size[1] + 0.01]} />
          <meshStandardMaterial color={tint(highlight?.has(c.id), flagged?.has(c.id), "#d6d3d1")} />
        </mesh>
      ))}
    </group>
  );
}

/** Starts a browser download of a blob. */
function downloadBlob(name: string, blob: Blob) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  // some browsers only download from an anchor in the document, and need the URL until the
  // download has started
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

const overlayBtn = "rounded-md border border-stone-300 bg-white/90 px-2.5 py-1 text-sm shadow-sm hover:bg-white disabled:opacity-50";

export default function House3D({ plan, upToLevel, highlight, flagged, exportName, onSaveModel, onSelect, className }: House3DProps) {
  // The level being walked, or null. Walk mode is on only while that floor is the one shown.
  const [walkLevel, setWalkLevel] = useState<number | null>(null);
  const [exportMsg, setExportMsg] = useState<string | null>(null);
  const [exporting, setExporting] = useState(false);
  const [savedMsg, setSavedMsg] = useState<string | null>(null);
  const houseRef = useRef<THREE.Group>(null);
  const [houseReady, setHouseReady] = useState(false);
  const attachHouse = useCallback((house: THREE.Group | null) => {
    houseRef.current = house;
    setHouseReady(house !== null);
  }, []);
  const [walkRoom, setWalkRoom] = useState<string | null>(null);
  const input = useRef<{ keys: Set<string>; buttons: WalkButtons }>({
    keys: new Set<string>(),
    buttons: { forward: false, back: false, left: false, right: false },
  });
  const hudRef = useRef<HTMLDivElement>(null);

  const b = planBounds(plan);
  const cx = (b.minX + b.maxX) / 2;
  const cy = (b.minY + b.maxY) / 2;
  const span = Math.max(b.maxX - b.minX, b.maxY - b.minY, 4);
  const floors = plan.floors.filter((f) => upToLevel === undefined || f.level <= upToLevel);
  const target: [number, number, number] = [cx, STOREY_HEIGHT_M * 0.5, -cy];

  // Walk on the chosen floor, or the highest one when no floor is chosen.
  const walkFloor = useMemo(
    () => plan.floors.find((f) => f.level === upToLevel) ?? plan.floors.reduce<Floor | undefined>((hi, f) => (!hi || f.level > hi.level ? f : hi), undefined),
    [plan.floors, upToLevel],
  );
  const walking = walkLevel !== null && walkLevel === walkFloor?.level;
  const start = useMemo(() => (walkFloor ? walkStart(walkFloor) : null), [walkFloor]);
  const reach = useMemo(() => (walking && walkFloor ? reachableRooms(walkFloor) : null), [walking, walkFloor]);
  // A floor with no start point cannot be walked: walkOn stays false, so the keys are not captured.
  const walkOn = walking && walkFloor && start;
  const keysOn = Boolean(walkOn);
  const baseY = walkFloor ? walkFloor.level * STOREY_HEIGHT_M + SLAB_M : 0;

  // Keyboard walking. Typing in a form field never moves the walker.
  useEffect(() => {
    if (!keysOn) return;
    const held = input.current;
    const typing = (t: EventTarget | null) => {
      const el = t as HTMLElement | null;
      return !!el && (el.tagName === "INPUT" || el.tagName === "TEXTAREA" || el.tagName === "SELECT" || el.isContentEditable);
    };
    const down = (e: KeyboardEvent) => {
      if (typing(e.target) || !WALK_KEYS.has(e.code)) return;
      if (e.code.startsWith("Arrow")) e.preventDefault();
      held.keys.add(e.code);
    };
    const up = (e: KeyboardEvent) => {
      if (!WALK_KEYS.has(e.code)) return;
      held.keys.delete(e.code);
    };
    const clear = () => held.keys.clear();
    window.addEventListener("keydown", down);
    window.addEventListener("keyup", up);
    window.addEventListener("blur", clear);
    return () => {
      window.removeEventListener("keydown", down);
      window.removeEventListener("keyup", up);
      window.removeEventListener("blur", clear);
      held.keys.clear();
      Object.assign(held.buttons, { forward: false, back: false, left: false, right: false });
    };
  }, [keysOn]);

  /** The visible house as a binary glTF, or null with a message when it cannot be made. */
  async function makeGlb(): Promise<Blob | null> {
    const house = houseRef.current;
    if (!house) {
      setExportMsg("The 3D view is not ready yet. Try again in a moment.");
      return null;
    }
    // loaded only when needed: the exporter is not part of the page's normal download
    const { GLTFExporter } = await import("three/examples/jsm/exporters/GLTFExporter.js");
    const result = await new GLTFExporter().parseAsync(house, { binary: true, onlyVisible: true });
    if (!(result instanceof ArrayBuffer)) throw new Error("the exporter did not return a binary file");
    return new Blob([result], { type: "model/gltf-binary" });
  }

  async function exportGlb() {
    if (!exportName) return;
    setExportMsg(null);
    setSavedMsg(null);
    setExporting(true);
    try {
      const blob = await makeGlb();
      if (blob) downloadBlob(exportName, blob);
    } catch (err) {
      setExportMsg(`Could not make the 3D file: ${err instanceof Error ? err.message : String(err)}`);
    } finally {
      setExporting(false);
    }
  }

  async function sendGlb() {
    if (!onSaveModel) return;
    setExportMsg(null);
    setSavedMsg(null);
    setExporting(true);
    try {
      const blob = await makeGlb();
      if (blob) {
        await onSaveModel(blob);
        setSavedMsg("Sent to Site Watch. Site photos will be compared with this model.");
      }
    } catch (err) {
      setExportMsg(`Could not send the 3D model: ${userMessage(err)}`);
    } finally {
      setExporting(false);
    }
  }

  const room = walkRoom && walkFloor ? walkFloor.rooms.find((r) => r.id === walkRoom) : undefined;

  return (
    <div className={`relative ${className ?? ""}`} data-testid="house-3d">
      <Canvas
        key={walkOn ? `walk-${walkFloor.level}` : "orbit"}
        shadows
        camera={
          walkOn
            ? { position: [start.at[0], baseY + EYE_HEIGHT_M, -start.at[1]], fov: 70, near: 0.05, far: 200 }
            : { position: [cx + span * 0.9, span * 1.1, -cy + span * 1.2], fov: 45 }
        }
        onPointerMissed={() => onSelect?.(null)}
      >
        <color attach="background" args={["#f5f5f4"]} />
        <hemisphereLight args={["#ffffff", "#a8a29e", 0.9]} />
        <directionalLight position={[cx + 10, 20, -cy + 15]} intensity={1.4} castShadow />
        {/* ground */}
        <mesh rotation={[-Math.PI / 2, 0, 0]} position={[cx, -0.01, -cy]} receiveShadow>
          <planeGeometry args={[span * 4, span * 4]} />
          <meshStandardMaterial color="#d9f99d" />
        </mesh>
        <group ref={attachHouse} name="naksha-house">
          {floors.map((f) => (
            <FloorMesh key={f.level} floor={f} highlight={highlight} flagged={flagged} onSelect={walkOn ? undefined : onSelect} />
          ))}
        </group>
        {/* open site deviation markers: orange spheres above the element, not part of the house */}
        {flagged &&
          floors.flatMap((f) =>
            [...flagged].flatMap((id) => {
              const at = elementAnchor(f, id);
              if (!at) return [];
              return [
                <mesh key={`dev-${id}`} name="deviation-marker" raycast={() => null} position={[at[0], f.level * STOREY_HEIGHT_M + 2.7, -at[1]]}>
                  <sphereGeometry args={[0.15, 16, 12]} />
                  <meshStandardMaterial color={FLAGGED} />
                </mesh>,
              ];
            }),
          )}
        {!walkOn && <OrbitControls target={target} makeDefault maxPolarAngle={Math.PI / 2.05} />}
        {walkOn && (
          <WalkControls
            key={walkFloor.level}
            floor={walkFloor}
            baseY={baseY}
            start={start}
            input={input}
            onRoom={setWalkRoom}
            onPose={(pose: Pose) => {
              const hud = hudRef.current;
              if (hud) {
                hud.dataset.x = pose.x.toFixed(2);
                hud.dataset.y = pose.y.toFixed(2);
              }
            }}
          />
        )}
      </Canvas>

      {!walkOn && (
        <div className="absolute left-2 top-2">
          <button
            type="button"
            className={overlayBtn}
            disabled={start === null}
            title={start === null ? "No room to walk in on this floor" : undefined}
            onClick={() => {
              if (!start) return;
              setWalkRoom(start.roomId);
              setWalkLevel(walkFloor ? walkFloor.level : null);
            }}
          >
            Walk inside
          </button>
        </div>
      )}

      {!walkOn && exportName && (
        <div className="absolute right-2 top-2 flex max-w-[55%] flex-col items-end gap-1">
          <button type="button" className={overlayBtn} disabled={!houseReady || exporting} onClick={exportGlb}>
            Download 3D model (.glb)
          </button>
          {onSaveModel && (
            <button type="button" className={overlayBtn} disabled={!houseReady || exporting} onClick={sendGlb} data-testid="send-glb">
              Send to Site Watch
            </button>
          )}
          <p data-testid="glb-note" className="rounded bg-white/90 p-1 text-xs text-stone-600">
            {onSaveModel
              ? "Download keeps a copy on this device; Send to Site Watch saves it with this design. "
              : "Saved to this device only. Sending it to Site Watch needs the live API. "}
            Includes the floors shown; pick the top floor for the whole house.
          </p>
          {savedMsg && (
            <p role="status" className="rounded bg-green-50 p-1 text-xs text-green-800">
              {savedMsg}
            </p>
          )}
          {exportMsg && (
            <p role="alert" className="rounded bg-red-50 p-1 text-xs text-red-800">
              {exportMsg}
            </p>
          )}
        </div>
      )}

      {walkOn && (
        <>
          <div
            ref={hudRef}
            data-testid="walk-hud"
            className="pointer-events-none absolute left-2 top-2 max-w-[60%] rounded-md bg-white/90 p-2 text-xs shadow-sm"
          >
            <p className="font-medium">Walking: {room ? roomLabel(room.type) : "between rooms"}</p>
            <p className="text-stone-600">Arrow keys or W A S D, or the buttons</p>
            {reach && unreachableNote(walkFloor, reach) && <p className="text-amber-800">{unreachableNote(walkFloor, reach)}</p>}
          </div>
          <div className="absolute right-2 top-2">
            <button type="button" className={overlayBtn} onClick={() => setWalkLevel(null)}>
              Exit walk
            </button>
          </div>
          <div className="absolute bottom-2 right-2">
            <WalkPad onChange={(k, pressed) => (input.current.buttons[k] = pressed)} />
          </div>
        </>
      )}
    </div>
  );
}
