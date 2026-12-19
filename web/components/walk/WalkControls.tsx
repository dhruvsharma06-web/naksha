"use client";

// Per-frame walk movement inside the Canvas. Renders nothing: it moves the camera.

import { useFrame } from "@react-three/fiber";
import { useMemo, useRef } from "react";
import { floorBounds } from "@/lib/plan/geometry";
import {
  cameraYaw,
  EYE_HEIGHT_M,
  inputFromKeys,
  roomAt,
  stepPose,
  walkObstacles,
  type Pose,
  type WalkButtons,
  type WalkStart,
} from "@/lib/plan/walk";
import type { Floor } from "@/lib/plan/types";

export function WalkControls(p: {
  floor: Floor;
  baseY: number;
  start: WalkStart;
  input: React.RefObject<{ keys: Set<string>; buttons: WalkButtons }>;
  onRoom: (roomId: string | null) => void;
  onPose: (pose: Pose) => void;
}): null {
  const { floor, baseY, start, input, onRoom, onPose } = p;
  const obstacles = useMemo(() => walkObstacles(floor), [floor]);
  const bounds = useMemo(() => floorBounds(floor), [floor]);
  const poseRef = useRef<Pose>({ x: start.at[0], y: start.at[1], heading: start.heading });
  const lastRoom = useRef<string | null | undefined>(undefined);

  useFrame((state, delta) => {
    const held = input.current;
    const walk = held ? inputFromKeys(held.keys, held.buttons) : { forward: 0 as const, turn: 0 as const };
    const next = stepPose(poseRef.current, walk, delta, obstacles, bounds);
    poseRef.current = next;
    state.camera.position.set(next.x, baseY + EYE_HEIGHT_M, -next.y);
    state.camera.rotation.set(0, cameraYaw(next.heading), 0);
    onPose(next);
    const room = roomAt(floor, [next.x, next.y])?.id ?? null;
    if (room !== lastRoom.current) {
      lastRoom.current = room;
      onRoom(room);
    }
  });
  return null;
}
