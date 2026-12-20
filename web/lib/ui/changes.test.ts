import { describe, expect, it } from "vitest";
import { CHANGE_TEXT_MAX, checkChangeText, jobStatusLabel, newVersionFrom } from "./changes";

describe("checkChangeText", () => {
  it("trims and accepts a normal request", () => {
    expect(checkChangeText("  Make the kitchen 1 m wider \n")).toEqual({ ok: true, text: "Make the kitchen 1 m wider" });
  });

  it("refuses empty and blank text", () => {
    expect(checkChangeText("")).toMatchObject({ ok: false });
    expect(checkChangeText("   \n\t")).toMatchObject({ ok: false, message: "Describe the change you want." });
  });

  it("allows exactly the limit and refuses one more", () => {
    expect(checkChangeText("a".repeat(CHANGE_TEXT_MAX))).toMatchObject({ ok: true });
    const over = checkChangeText("a".repeat(CHANGE_TEXT_MAX + 1));
    expect(over).toMatchObject({ ok: false });
    expect(over.ok ? "" : over.message).toContain(String(CHANGE_TEXT_MAX + 1));
  });
});

describe("newVersionFrom", () => {
  it("reads {v}, {version} or a bare number", () => {
    expect(newVersionFrom({ v: 3 })).toBe(3);
    expect(newVersionFrom({ version: 2 })).toBe(2);
    expect(newVersionFrom(4)).toBe(4);
  });

  it("returns null for anything that is not a whole version from 1", () => {
    for (const bad of [null, undefined, "3", { v: "3" }, { v: 0 }, { v: 1.5 }, { v: -2 }, [], {}, Number.NaN]) {
      expect(newVersionFrom(bad)).toBeNull();
    }
  });
});

describe("jobStatusLabel", () => {
  it("names every job status", () => {
    expect(["queued", "running", "done", "error"].map((s) => jobStatusLabel(s as "queued"))).toEqual([
      "Waiting to start",
      "Making the change",
      "Done",
      "Failed",
    ]);
  });
});
