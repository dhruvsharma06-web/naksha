// Pure helpers for the Design Studio and plan-import screens. The limits and lists mirror the
// drafts in docs/contract-change-requests.md (CR-15, CR-16, CR-17) and docs/studio-design.md;
// none of it is in the contract yet, so the Studio screens only preview files and never send them.
// The one exception is site_photo: POST /projects/{id}/photos is in the contract, but its type and
// size limits are not (CR-3), so the browser checks the CR-15 draft limits before uploading.

import type { Plan } from "../plan/types";
import { roomLabel } from "./rooms";

export type UploadPurpose = "room_photo" | "plan_image" | "site_photo";

const IMAGE_TYPES = ["image/jpeg", "image/png", "image/webp"];
const MB = 1_000_000;

/** Allowed file types and size per upload purpose (CR-15 draft). */
export const UPLOAD_RULES: Record<UploadPurpose, { types: string[]; maxBytes: number; accept: string }> = {
  room_photo: { types: IMAGE_TYPES, maxBytes: 15 * MB, accept: IMAGE_TYPES.join(",") },
  site_photo: { types: IMAGE_TYPES, maxBytes: 15 * MB, accept: IMAGE_TYPES.join(",") },
  plan_image: {
    types: [...IMAGE_TYPES, "application/pdf"],
    maxBytes: 20 * MB,
    accept: [...IMAGE_TYPES, "application/pdf"].join(","),
  },
};

export type UploadCheck = { ok: true; kind: "image" | "pdf" } | { ok: false; message: string };

/** Checks a picked file against the CR-15 limits before it is previewed. */
export function checkUpload(purpose: UploadPurpose, file: { type: string; size: number }): UploadCheck {
  const rule = UPLOAD_RULES[purpose];
  if (!rule.types.includes(file.type)) {
    const names = purpose === "plan_image" ? "JPEG, PNG, WebP or PDF" : "JPEG, PNG or WebP";
    return { ok: false, message: `Pick a ${names} file.` };
  }
  if (file.size <= 0) return { ok: false, message: "The file is empty." };
  if (file.size > rule.maxBytes) {
    return { ok: false, message: `The file is ${(file.size / MB).toFixed(1)} MB; the limit is ${rule.maxBytes / MB} MB.` };
  }
  return { ok: true, kind: file.type === "application/pdf" ? "pdf" : "image" };
}

/** Styles for restyle and exterior (CR-16 draft). */
export const STUDIO_STYLES = [
  "modern",
  "minimal",
  "traditional_indian",
  "contemporary_indian",
  "industrial",
  "scandinavian",
] as const;
export type StudioStyle = (typeof STUDIO_STYLES)[number];

export function styleLabel(style: StudioStyle): string {
  const words = style.replace(/_/g, " ").replace("indian", "Indian");
  return words.charAt(0).toUpperCase() + words.slice(1);
}

export const STUDIO_NOTES_MAX = 500; // CR-16 draft, same as CR-4 style limits

/** "#abc", "abc", "#AABBCC" -> "#AABBCC"; anything else -> null. */
export function normaliseHex(input: string): string | null {
  const s = input.trim().replace(/^#/, "");
  if (/^[0-9a-fA-F]{6}$/.test(s)) return `#${s.toUpperCase()}`;
  if (/^[0-9a-fA-F]{3}$/.test(s)) return `#${[...s].map((c) => c + c).join("").toUpperCase()}`;
  return null;
}

// Claude 4.7 and later read images up to 2576 px on the long edge and 4784 image tokens,
// where tokens = ceil(w / 28) * ceil(h / 28); larger images are downscaled (docs/studio-design.md).
const MAX_EDGE = 2576;
const MAX_TOKENS = 4784;
const tokens = (w: number, h: number) => Math.ceil(w / 28) * Math.ceil(h / 28);

/** The largest same-shape size within the model's image limits; the browser resizes to it before upload. */
export function resizeTarget(width: number, height: number): { width: number; height: number; tokens: number } {
  if (!(width > 0 && height > 0)) throw new Error("image size must be positive");
  const fits = (w: number, h: number) => w <= MAX_EDGE && h <= MAX_EDGE && tokens(w, h) <= MAX_TOKENS;
  if (fits(width, height)) return { width, height, tokens: tokens(width, height) };
  const landscape = width >= height;
  const long = landscape ? width : height;
  const short = landscape ? height : width;
  for (let l = Math.min(long, MAX_EDGE); l > 0; l--) {
    const s = Math.max(1, Math.round((short * l) / long));
    const [w, h] = landscape ? [l, s] : [s, l];
    if (fits(w, h)) return { width: w, height: h, tokens: tokens(w, h) };
  }
  throw new Error("unreachable: a 1 px image always fits");
}

export interface RoomChoice {
  id: string;
  label: string;
}

/** Rooms a palette can be asked for, labelled with their floor ("Kitchen (ground)"). */
export function roomChoices(plan: Plan): RoomChoice[] {
  return plan.floors.flatMap((f) =>
    f.rooms.map((r) => ({ id: r.id, label: `${roomLabel(r.type)} (${f.level === 0 ? "ground" : `floor ${f.level}`})` })),
  );
}

export type StudioFeature = "restyle" | "recolour" | "palette" | "exterior";

/** What each Studio action waits on before it can run (shown under its button). */
export const WAITS_ON: Record<StudioFeature | "plan_import", string> = {
  restyle: "Waits on CR-15 uploads and the CR-16 restyle endpoint.",
  recolour: "Waits on CR-15 uploads and the CR-16 recolour endpoint.",
  palette: "Waits on CR-15 uploads and the CR-16 palette endpoint.",
  exterior: "Waits on CR-15 uploads, the CR-16 exterior endpoint and a still of the 3D view.",
  plan_import: "Waits on CR-15 uploads and CR-17 plan import.",
};

export function formatBytes(n: number): string {
  if (n < 1000) return `${n} B`;
  if (n < MB) return `${(n / 1000).toFixed(0)} kB`;
  return `${(n / MB).toFixed(1)} MB`;
}
