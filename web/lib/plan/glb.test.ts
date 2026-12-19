import { describe, expect, it } from "vitest";
import { glbFileName, GlbError, readGlbJson } from "./glb";

/** Builds a GLB: 12-byte header, then one chunk (length padded to 4 with spaces). */
function buildGlb(opts: { json?: string; version?: number; magic?: number; chunkType?: number } = {}): ArrayBuffer {
  const json = opts.json ?? '{"asset":{"version":"2.0"}}';
  const bytes = new TextEncoder().encode(json);
  const padded = Math.ceil(bytes.length / 4) * 4;
  const buf = new ArrayBuffer(20 + padded);
  const view = new DataView(buf);
  view.setUint32(0, opts.magic ?? 0x46546c67, true);
  view.setUint32(4, opts.version ?? 2, true);
  view.setUint32(8, buf.byteLength, true);
  view.setUint32(12, padded, true);
  view.setUint32(16, opts.chunkType ?? 0x4e4f534a, true);
  const body = new Uint8Array(buf, 20, padded).fill(0x20);
  body.set(bytes);
  return buf;
}

describe("glbFileName", () => {
  it("file names", () => {
    expect(glbFileName("sample-2bhk", 1, 0)).toBe("naksha-sample-2bhk-v1-up-to-floor-0.glb");
  });
  it("makes unsafe ids safe", () => {
    expect(glbFileName("My Project/1", 2, 1)).toBe("naksha-my-project-1-v2-up-to-floor-1.glb");
  });
  it("names an empty id project", () => {
    expect(glbFileName("", 1, 0)).toBe("naksha-project-v1-up-to-floor-0.glb");
  });
});

describe("readGlbJson", () => {
  it("reads a hand-built GLB", () => {
    expect(readGlbJson(buildGlb())).toEqual({ asset: { version: "2.0" } });
  });

  it("bad magic", () => {
    const buf = new ArrayBuffer(20);
    new Uint8Array(buf).set(new TextEncoder().encode("abcd"));
    expect(() => readGlbJson(buf)).toThrow(new GlbError("not a .glb file"));
  });

  it("version 1", () => {
    expect(() => readGlbJson(buildGlb({ version: 1 }))).toThrow("unsupported glTF version 1");
  });

  it("truncated", () => {
    expect(() => readGlbJson(buildGlb().slice(0, 12))).toThrow("truncated .glb file");
    expect(() => readGlbJson(buildGlb().slice(0, 24))).toThrow("truncated .glb file");
  });

  it("wrong chunk type", () => {
    expect(() => readGlbJson(buildGlb({ chunkType: 0x004e4942 }))).toThrow("first chunk is not JSON");
  });
});
