// Test-only: read repo fixtures straight from ../fixtures (the source of truth).
import { readFileSync } from "node:fs";
import { join } from "node:path";
import type { Plan } from "./types";

export function loadFixture<T = Plan>(name: string): T {
  return JSON.parse(readFileSync(join(__dirname, "..", "..", "..", "fixtures", name), "utf8")) as T;
}
