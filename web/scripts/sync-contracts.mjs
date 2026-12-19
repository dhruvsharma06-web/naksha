// Copies contract files into the web app so the browser and the bundler can read them.
// Source of truth stays in ../contracts and ../fixtures; the copies are git-ignored.
//   contracts/plan.schema.json -> lib/generated/plan.schema.json   (browser-side validation)
//   contracts/plan.schema.json -> lib/generated/plan-validator.js (precompiled validator: the page CSP
//                                  forbids eval, so the browser must not compile the schema at run time)
//   fixtures/*.json            -> public/sample/*.json             (sample mode, labelled SAMPLE)
import { copyFileSync, mkdirSync, readFileSync, readdirSync, rmSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import Ajv2020 from "ajv/dist/2020.js";
import standaloneCode from "ajv/dist/standalone/index.js";

const web = join(dirname(fileURLToPath(import.meta.url)), "..");
const repo = join(web, "..");

const genDir = join(web, "lib", "generated");
mkdirSync(genDir, { recursive: true });
copyFileSync(join(repo, "contracts", "plan.schema.json"), join(genDir, "plan.schema.json"));

// Precompile the schema with ajv standalone so the browser never needs eval / new Function.
const ajv = new Ajv2020({ allErrors: true, strict: false, code: { source: true } });
const validate = ajv.compile(JSON.parse(readFileSync(join(genDir, "plan.schema.json"), "utf8")));
writeFileSync(join(genDir, "plan-validator.js"), standaloneCode(ajv, validate));

const sampleDir = join(web, "public", "sample");
rmSync(sampleDir, { recursive: true, force: true });
mkdirSync(sampleDir, { recursive: true });
const fixtures = readdirSync(join(repo, "fixtures")).filter((f) => f.endsWith(".json"));
for (const f of fixtures) copyFileSync(join(repo, "fixtures", f), join(sampleDir, f));

console.log(`synced plan.schema.json, plan-validator.js and ${fixtures.length} fixtures`);
