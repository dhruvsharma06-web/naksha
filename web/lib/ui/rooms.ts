// Room colours and labels for drawings. Unknown room types get a neutral colour.
const COLOURS: Record<string, string> = {
  living: "#fde68a",
  family_lounge: "#fde68a",
  dining: "#fed7aa",
  kitchen: "#fca5a5",
  bedroom: "#bfdbfe",
  toilet: "#a5f3fc",
  bath: "#a5f3fc",
  puja: "#f5d0fe",
  stairs: "#d6d3d1",
  staircase: "#d6d3d1",
  stair: "#d6d3d1",
  passage: "#e7e5e4",
  store: "#d9f99d",
  balcony: "#bbf7d0",
  parking: "#e5e7eb",
};

export function roomColour(type: string): string {
  return COLOURS[type.trim().toLowerCase()] ?? "#f3f4f6";
}

export function roomLabel(type: string): string {
  const t = type.trim().replace(/[_-]+/g, " ");
  return t.charAt(0).toUpperCase() + t.slice(1);
}
