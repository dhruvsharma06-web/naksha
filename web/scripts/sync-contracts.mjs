// Copies contract files into the web app so the browser and the bundler can read them.
// Source of truth stays in ../contracts and ../fixtures; the copies are git-ignored.
//   contracts/plan.schema.json -> lib/generated/plan.schema.json   (browser-side validation)
//   fixtures/*.json            -> public/sample/*.json             (sample mode, labelled SAMPLE)
import { copyFileSync, mkdirSync, readdirSync, rmSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const web = join(dirname(fileURLToPath(import.meta.url)), "..");
const repo = join(web, "..");

const genDir = join(web, "lib", "generated");
mkdirSync(genDir, { recursive: true });
copyFileSync(join(repo, "contracts", "plan.schema.json"), join(genDir, "plan.schema.json"));

const sampleDir = join(web, "public", "sample");
rmSync(sampleDir, { recursive: true, force: true });
mkdirSync(sampleDir, { recursive: true });
const fixtures = readdirSync(join(repo, "fixtures")).filter((f) => f.endsWith(".json"));
for (const f of fixtures) copyFileSync(join(repo, "fixtures", f), join(sampleDir, f));

console.log(`synced plan.schema.json and ${fixtures.length} fixtures`);
