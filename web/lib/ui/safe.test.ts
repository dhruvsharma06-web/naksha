import { describe, expect, test } from "vitest";
import { ApiError } from "../api/client";
import {
  checkJsonImport,
  checkSignature,
  safeHttpUrl,
  sniffFileType,
  userMessage,
} from "./safe";

const ascii = (s: string): number[] => Array.from(s, (c) => c.charCodeAt(0));
const JPEG = new Uint8Array([0xff, 0xd8, 0xff, 0xe0, 0, 0, 0, 0, 0, 0, 0, 0]);
const PNG = new Uint8Array([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a, 0, 0, 0, 0]);
const WEBP = new Uint8Array([...ascii("RIFF"), 1, 2, 3, 4, ...ascii("WEBP")]);
const WAVE = new Uint8Array([...ascii("RIFF"), 1, 2, 3, 4, ...ascii("WAVE")]);
const PDF = new Uint8Array(ascii("%PDF-1.4\n12345"));
const EXE = new Uint8Array([...ascii("MZ"), 0x90, 0, 0, 0, 0, 0, 0, 0, 0, 0]);

const U1 =
  "https://portal.mcgm.gov.in/irj/go/km/docs/documents/Unified%20Schedule%20of%20Rates/City%20Engineering/SOR%20Bldg%2001-05-2018%20GST-compressed.pdf";

describe("safeHttpUrl", () => {
  test("test_safeHttpUrl_keeps_fixture_url", () => expect(safeHttpUrl(U1)).toBe(U1));
  test("test_safeHttpUrl_normalises", () =>
    expect(safeHttpUrl("http://example.com")).toBe("http://example.com/"));
  test("test_safeHttpUrl_trims", () =>
    expect(safeHttpUrl("  https://example.com/a  ")).toBe("https://example.com/a"));
  test("test_safeHttpUrl_blocks_javascript_variants", () => {
    for (const v of ["javascript:alert(1)", " JaVaScRiPt:alert(1)", "java\tscript:alert(1)"]) {
      expect(safeHttpUrl(v)).toBeNull();
    }
  });
  test("test_safeHttpUrl_blocks_other_schemes", () => {
    for (const v of [
      "data:text/html,<script>alert(1)</script>",
      "vbscript:x",
      "file:///etc/passwd",
      "ftp://x.example/y",
      "blob:https://a.example/1",
    ]) {
      expect(safeHttpUrl(v)).toBeNull();
    }
  });
  test("test_safeHttpUrl_blocks_relative", () => {
    expect(safeHttpUrl("/sample/x.json")).toBeNull();
    expect(safeHttpUrl("//evil.example/x")).toBeNull();
  });
  test("test_safeHttpUrl_blocks_credentials", () =>
    expect(safeHttpUrl("https://user:pw@example.com/")).toBeNull());
  test("test_safeHttpUrl_non_strings_and_empty", () => {
    for (const v of [undefined, null, 123, {}, "", "   "]) expect(safeHttpUrl(v)).toBeNull();
  });
  test("test_safeHttpUrl_too_long", () =>
    expect(safeHttpUrl("https://example.com/" + "a".repeat(2048))).toBeNull());
});

describe("checkJsonImport", () => {
  const WRONG = { ok: false, message: "Pick a .json plan_json file." };
  test("test_checkJsonImport_accepts", () => {
    for (const f of [
      { name: "plan.json", type: "application/json", size: 5000 },
      { name: "PLAN.JSON", type: "", size: 10 },
      { name: "plan.json", type: "text/plain", size: 10 },
      { name: "plan.json", type: "application/json", size: 2_000_000 },
    ]) {
      expect(checkJsonImport(f)).toEqual({ ok: true });
    }
  });
  test("test_checkJsonImport_wrong_type", () => {
    expect(checkJsonImport({ name: "notes.txt", type: "text/plain", size: 10 })).toEqual(WRONG);
    expect(checkJsonImport({ name: "plan.png", type: "image/png", size: 10 })).toEqual(WRONG);
  });
  test("test_checkJsonImport_empty", () =>
    expect(checkJsonImport({ name: "plan.json", type: "application/json", size: 0 })).toEqual({
      ok: false,
      message: "The file is empty.",
    }));
  test("test_checkJsonImport_too_big", () =>
    expect(
      checkJsonImport({ name: "plan.json", type: "application/json", size: 2_000_001 }),
    ).toEqual({
      ok: false,
      message: "That file is larger than 2 MB; a plan_json is much smaller.",
    }));
});

describe("sniffFileType and checkSignature", () => {
  test("test_sniffFileType_known", () => {
    expect(sniffFileType(JPEG)).toBe("image/jpeg");
    expect(sniffFileType(PNG)).toBe("image/png");
    expect(sniffFileType(WEBP)).toBe("image/webp");
    expect(sniffFileType(PDF)).toBe("application/pdf");
  });
  test("test_sniffFileType_unknown", () => {
    expect(sniffFileType(WAVE)).toBeNull();
    expect(sniffFileType(EXE)).toBeNull();
    expect(sniffFileType(new Uint8Array([0xff, 0xd8]))).toBeNull();
    expect(sniffFileType(new Uint8Array([]))).toBeNull();
  });
  test("test_checkSignature_match", () =>
    expect(checkSignature("image/jpeg", JPEG)).toEqual({ ok: true }));
  test("test_checkSignature_mismatch", () => {
    expect(checkSignature("image/jpeg", EXE)).toEqual({
      ok: false,
      message: "This file does not look like a JPEG file; it may be renamed or damaged.",
    });
    expect(checkSignature("image/png", JPEG)).toEqual({
      ok: false,
      message: "This file does not look like a PNG file; it may be renamed or damaged.",
    });
    expect(checkSignature("text/plain", PDF)).toEqual({
      ok: false,
      message: "This file does not look like a supported file; it may be renamed or damaged.",
    });
  });
});

describe("userMessage", () => {
  test("test_userMessage_error_and_string", () => {
    expect(userMessage(new Error("could not load plan_2bhk.json"))).toBe(
      "could not load plan_2bhk.json",
    );
    expect(userMessage("boom")).toBe("boom");
    expect(userMessage(new ApiError(502, "http_502", "Bad Gateway", true))).toBe("Bad Gateway");
  });
  test("test_userMessage_fallback", () => {
    expect(userMessage({ code: 1 })).toBe("Something went wrong.");
    expect(userMessage(undefined)).toBe("Something went wrong.");
    expect(userMessage(new Error("\n\t "))).toBe("Something went wrong.");
  });
  test("test_userMessage_strips_controls", () =>
    expect(userMessage(new Error("bad\u0000\u001b[31m gateway\n\nretry"))).toBe(
      "bad [31m gateway retry",
    ));
  test("test_userMessage_truncates", () => {
    const m = userMessage("x".repeat(1000));
    expect(m).toHaveLength(300);
    expect(m.endsWith("…")).toBe(true);
    expect(m.startsWith("x".repeat(299))).toBe(true);
    expect(userMessage("abcdef", 4)).toBe("abc…");
  });
});
