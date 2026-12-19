import { readdirSync, readFileSync, statSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, test } from "vitest";

const WEB_ROOT = join(__dirname, "..", "..");
const EXCLUDED = new Set(["lib/api/types.ts", "lib/plan/fixtures.test-helper.ts"]);
const STORAGE_ALLOWED = new Set(["components/editor/EditorApp.tsx", "components/cost/BudgetPanel.tsx"]);

/** All .ts/.tsx files under app, components, lib, as paths relative to web/ with "/" separators. */
function sourceFiles(): string[] {
  const out: string[] = [];
  const walk = (rel: string): void => {
    for (const name of readdirSync(join(WEB_ROOT, rel))) {
      const r = `${rel}/${name}`;
      if (statSync(join(WEB_ROOT, r)).isDirectory()) walk(r);
      else if (/\.tsx?$/.test(name) && !name.endsWith(".test.ts") && !EXCLUDED.has(r)) out.push(r);
    }
  };
  for (const dir of ["app", "components", "lib"]) walk(dir);
  return out.sort();
}

/** Problems in one file, as "<path>: <rule>" strings. */
function auditSource(path: string, content: string): string[] {
  const problems: string[] = [];
  const add = (rule: string): number => problems.push(`${path}: ${rule}`);
  if (/dangerouslySetInnerHTML|\.innerHTML\s*=|document\.write\s*\(/.test(content)) add("inner-html");
  if (/\bconsole\.(log|info|warn|error|debug|trace)\s*\(/.test(content)) add("console");
  if (/\beval\s*\(|new Function\s*\(/.test(content)) add("eval");
  if (
    /sessionStorage|document\.cookie/.test(content) ||
    (/localStorage\.setItem\s*\(/.test(content) && !STORAGE_ALLOWED.has(path))
  ) {
    add("storage");
  }
  if (/href=\{[^}]*(_url|\.url)\b/.test(content)) add("href-from-data");
  let i = content.indexOf('target="_blank"');
  while (i !== -1) {
    if (!content.slice(Math.max(0, i - 200), i + 200).includes("noopener")) {
      add("blank-noopener");
      break;
    }
    i = content.indexOf('target="_blank"', i + 1);
  }
  return problems;
}

describe("source audit", () => {
  test("test_tree_is_clean", () => {
    const problems = sourceFiles().flatMap((f) => auditSource(f, readFileSync(join(WEB_ROOT, f), "utf8")));
    expect(problems).toEqual([]);
  });
  test("test_file_list", () => {
    const files = sourceFiles();
    expect(files).toContain("app/projects/[id]/quotes/page.tsx");
    expect(files).toContain("components/studio/FilePick.tsx");
    expect(files).not.toContain("lib/api/types.ts");
    expect(files.filter((f) => f.endsWith(".test.ts"))).toEqual([]);
  });
  test("test_rule_inner_html", () =>
    expect(auditSource("components/X.tsx", "<div dangerouslySetInnerHTML={{__html: s}} />")).toEqual([
      "components/X.tsx: inner-html",
    ]));
  test("test_rule_console", () =>
    expect(auditSource("components/X.tsx", "console.log(token)").join()).toContain(": console"));
  test("test_rule_eval", () => {
    expect(auditSource("components/X.tsx", "eval(code)").join()).toContain(": eval");
    expect(auditSource("components/X.tsx", "new Function(code)").join()).toContain(": eval");
  });
  test("test_rule_storage", () => {
    expect(auditSource("components/Y.tsx", "localStorage.setItem('t', tok)")).toContain("components/Y.tsx: storage");
    expect(auditSource("components/Y.tsx", "sessionStorage.setItem('a','b')").join()).toContain(": storage");
    expect(auditSource("components/Y.tsx", "document.cookie = x").join()).toContain(": storage");
  });
  test("test_rule_storage_allowlist", () =>
    expect(auditSource("components/editor/EditorApp.tsx", "window.localStorage.setItem(K, v)")).toEqual([]));
  test("test_rule_href_from_data", () => {
    expect(auditSource("components/X.tsx", "<a href={b.source_url}>").join()).toContain(": href-from-data");
    expect(auditSource("components/X.tsx", "<a href={item.url}>").join()).toContain(": href-from-data");
  });
  test("test_rule_sanitised_href_ok", () =>
    expect(
      auditSource("components/X.tsx", '<a href={sourceHref} target="_blank" rel="noopener noreferrer">'),
    ).toEqual([]));
  test("test_rule_blank_noopener", () =>
    expect(auditSource("components/X.tsx", '<a href={h} target="_blank">').join()).toContain(": blank-noopener"));
});
