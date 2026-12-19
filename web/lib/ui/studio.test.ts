import { describe, expect, it } from "vitest";
import { loadFixture } from "../plan/fixtures.test-helper";
import {
  STUDIO_STYLES,
  WAITS_ON,
  checkUpload,
  formatBytes,
  normaliseHex,
  resizeTarget,
  roomChoices,
  styleLabel,
} from "./studio";

describe("checkUpload", () => {
  it("room and site photos take images only, up to 15 MB", () => {
    expect(checkUpload("room_photo", { type: "image/jpeg", size: 2_400_000 })).toEqual({ ok: true, kind: "image" });
    expect(checkUpload("site_photo", { type: "image/webp", size: 2_400_000 })).toEqual({ ok: true, kind: "image" });
    expect(checkUpload("site_photo", { type: "application/pdf", size: 1000 })).toMatchObject({ ok: false });
    expect(checkUpload("room_photo", { type: "application/pdf", size: 1000 })).toEqual({
      ok: false,
      message: "Pick a JPEG, PNG or WebP file.",
    });
    expect(checkUpload("room_photo", { type: "image/png", size: 15_000_001 })).toEqual({
      ok: false,
      message: "The file is 15.0 MB; the limit is 15 MB.",
    });
  });

  it("plan drawings also take PDF, up to 20 MB", () => {
    expect(checkUpload("plan_image", { type: "application/pdf", size: 20_000_000 })).toEqual({ ok: true, kind: "pdf" });
    expect(checkUpload("plan_image", { type: "application/pdf", size: 20_000_001 }).ok).toBe(false);
    expect(checkUpload("plan_image", { type: "image/svg+xml", size: 10 })).toEqual({
      ok: false,
      message: "Pick a JPEG, PNG, WebP or PDF file.",
    });
  });

  it("rejects an empty file", () => {
    expect(checkUpload("plan_image", { type: "image/png", size: 0 })).toEqual({ ok: false, message: "The file is empty." });
  });
});

describe("normaliseHex", () => {
  it("accepts 3 and 6 digit forms with or without #", () => {
    expect(normaliseHex("#e8dcc4")).toBe("#E8DCC4");
    expect(normaliseHex("e8dcc4")).toBe("#E8DCC4");
    expect(normaliseHex(" #abc ")).toBe("#AABBCC");
  });

  it("rejects anything else", () => {
    for (const bad of ["", "#abcd", "#ggg000", "red", "#12345"]) expect(normaliseHex(bad)).toBeNull();
  });
});

describe("resizeTarget", () => {
  // Same numbers as the table in docs/studio-design.md.
  it("phone photo and A4 scan shrink to fit the image-token limit", () => {
    expect(resizeTarget(4032, 3024)).toEqual({ width: 2212, height: 1659, tokens: 4740 });
    expect(resizeTarget(3024, 4032)).toEqual({ width: 1659, height: 2212, tokens: 4740 });
    expect(resizeTarget(2480, 3508)).toEqual({ width: 1623, height: 2296, tokens: 4756 });
  });

  it("an image already within the limits is unchanged", () => {
    expect(resizeTarget(1920, 1080)).toEqual({ width: 1920, height: 1080, tokens: 2691 });
    expect(resizeTarget(1, 1)).toEqual({ width: 1, height: 1, tokens: 1 });
  });

  it("a long panorama is limited by the edge, not the tokens", () => {
    const r = resizeTarget(10000, 1000);
    expect(r.width).toBeLessThanOrEqual(2576);
    expect(r.tokens).toBeLessThanOrEqual(4784);
  });

  it("rejects a zero size", () => {
    expect(() => resizeTarget(0, 10)).toThrow();
  });
});

describe("labels and lists", () => {
  it("style labels read naturally", () => {
    expect(styleLabel("traditional_indian")).toBe("Traditional Indian");
    expect(STUDIO_STYLES.map(styleLabel)).toContain("Scandinavian");
  });

  it("room choices cover every room on every floor", () => {
    const villa = loadFixture("plan_g1_villa.json");
    const choices = roomChoices(villa);
    expect(choices).toHaveLength(villa.floors.reduce((n, f) => n + f.rooms.length, 0));
    expect(choices.some((c) => c.label.endsWith("(floor 1)"))).toBe(true);
    expect(new Set(choices.map((c) => c.id)).size).toBe(choices.length);
  });

  it("every action says what it waits on", () => {
    for (const text of Object.values(WAITS_ON)) expect(text).toMatch(/^Waits on CR-1[5-7]/);
  });

  it("formats sizes", () => {
    expect(formatBytes(512)).toBe("512 B");
    expect(formatBytes(2_400_000)).toBe("2.4 MB");
    expect(formatBytes(48_000)).toBe("48 kB");
  });
});
