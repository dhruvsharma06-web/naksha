// Pure checks for untrusted input in the browser (S4.1). See web/SECURITY.md.

/** Longest URL accepted from data. */
export const MAX_URL_CHARS = 2048;

/**
 * Returns a normalised absolute http(s) URL (URL.href) that is safe to put in an href, or null.
 * Never throws.
 */
export function safeHttpUrl(value: unknown): string | null {
  if (typeof value !== "string") return null;
  const trimmed = value.trim();
  if (trimmed === "" || trimmed.length > MAX_URL_CHARS) return null;
  let url: URL;
  try {
    url = new URL(trimmed);
  } catch {
    return null;
  }
  if (url.protocol !== "http:" && url.protocol !== "https:") return null;
  if (url.username !== "" || url.password !== "") return null;
  return url.href;
}

export type FileCheck = { ok: true } | { ok: false; message: string };

/** Same limit the editor used before (2 MB); a plan_json is far smaller. */
export const JSON_IMPORT_MAX_BYTES = 2_000_000;

/** Checks a file picked for "Import JSON" before it is read. */
export function checkJsonImport(file: { name: string; type: string; size: number }): FileCheck {
  const jsonType = file.type === "application/json" || file.type === "text/json";
  const looseType = file.type === "" || file.type === "text/plain";
  if (!jsonType && !(looseType && file.name.toLowerCase().endsWith(".json"))) {
    return { ok: false, message: "Pick a .json plan_json file." };
  }
  if (file.size <= 0) return { ok: false, message: "The file is empty." };
  if (file.size > JSON_IMPORT_MAX_BYTES) {
    return { ok: false, message: "That file is larger than 2 MB; a plan_json is much smaller." };
  }
  return { ok: true };
}

export type SniffedType = "image/jpeg" | "image/png" | "image/webp" | "application/pdf";

/** How many leading bytes sniffFileType needs. */
export const SNIFF_BYTES = 12;

function startsWith(bytes: Uint8Array, sig: number[], at = 0): boolean {
  if (bytes.length < at + sig.length) return false;
  return sig.every((b, i) => bytes[at + i] === b);
}

/** Detects the real type from leading bytes, or null. Never throws. */
export function sniffFileType(bytes: Uint8Array): SniffedType | null {
  if (startsWith(bytes, [0xff, 0xd8, 0xff])) return "image/jpeg";
  if (startsWith(bytes, [0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a])) return "image/png";
  if (startsWith(bytes, [0x52, 0x49, 0x46, 0x46]) && startsWith(bytes, [0x57, 0x45, 0x42, 0x50], 8)) {
    return "image/webp";
  }
  if (startsWith(bytes, [0x25, 0x50, 0x44, 0x46, 0x2d])) return "application/pdf";
  return null;
}

const LABELS: Record<SniffedType, string> = {
  "image/jpeg": "JPEG",
  "image/png": "PNG",
  "image/webp": "WebP",
  "application/pdf": "PDF",
};

/** ok when the leading bytes match the declared type. */
export function checkSignature(declaredType: string, bytes: Uint8Array): FileCheck {
  if (sniffFileType(bytes) === declaredType) return { ok: true };
  const label = Object.hasOwn(LABELS, declaredType) ? LABELS[declaredType as SniffedType] : "supported";
  return {
    ok: false,
    message: `This file does not look like a ${label} file; it may be renamed or damaged.`,
  };
}

export const USER_MESSAGE_MAX = 300;
export const FALLBACK_MESSAGE = "Something went wrong.";

/**
 * Text safe and short enough to show a user for an error. Never throws.
 * React still escapes the result when it is rendered.
 */
export function userMessage(err: unknown, max: number = USER_MESSAGE_MAX): string {
  let raw: string;
  if (err instanceof Error) raw = err.message;
  else if (typeof err === "string") raw = err;
  else return FALLBACK_MESSAGE;
  if (typeof raw !== "string") return FALLBACK_MESSAGE;
  const text = raw
    .replace(/[\u0000-\u001F\u007F-\u009F]+/g, " ")
    .replace(/\s+/g, " ")
    .trim();
  if (text === "") return FALLBACK_MESSAGE;
  if (text.length > max) return text.slice(0, max - 1) + "…";
  return text;
}
