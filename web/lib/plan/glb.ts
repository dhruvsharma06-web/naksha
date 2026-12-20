// Helpers for the 3D model download (F2.4). The model is exported in the browser only; sending it
// to S3 goes through saveDesignModel in lib/api/client.ts (proposed in CR-15 and CR-22).

export class GlbError extends Error {}

const MAGIC = 0x46546c67; // "glTF", little endian
const JSON_CHUNK = 0x4e4f534a; // "JSON"

/** "naksha-<slug>-v<version>-up-to-floor-<level>.glb"; slug is the project id made file-safe. */
export function glbFileName(projectId: string, version: number, upToLevel: number): string {
  const slug = projectId.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "") || "project";
  return `naksha-${slug}-v${version}-up-to-floor-${upToLevel}.glb`;
}

/** Parses a GLB 2.0 header and its first (JSON) chunk. */
export function readGlbJson(buf: ArrayBuffer): unknown {
  if (buf.byteLength < 4 || new DataView(buf).getUint32(0, true) !== MAGIC) throw new GlbError("not a .glb file");
  if (buf.byteLength < 12) throw new GlbError("truncated .glb file");
  const view = new DataView(buf);
  const version = view.getUint32(4, true);
  if (version !== 2) throw new GlbError(`unsupported glTF version ${version}`);
  if (buf.byteLength < 20) throw new GlbError("truncated .glb file");
  const length = view.getUint32(12, true);
  if (20 + length > buf.byteLength) throw new GlbError("truncated .glb file");
  if (view.getUint32(16, true) !== JSON_CHUNK) throw new GlbError("first chunk is not JSON");
  const text = new TextDecoder().decode(new Uint8Array(buf, 20, length));
  try {
    return JSON.parse(text);
  } catch {
    throw new GlbError("first chunk is not JSON");
  }
}
