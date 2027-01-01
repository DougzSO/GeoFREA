import { test } from "node:test";
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { cpSync, mkdtempSync, readFileSync, readdirSync, rmSync, writeFileSync, existsSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { missingKeys } from "../scripts/check_i18n.mjs";
import { brokenLinks } from "../scripts/check_links.mjs";

const web = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const hugo = (args, cwd = web) =>
  execFileSync("hugo", ["--minify", "--panicOnWarning", "--enableGitInfo=false", ...args], { cwd, encoding: "utf8", stdio: ["ignore", "pipe", "pipe"] });

function workCopy() {
  const d = mkdtempSync(join(tmpdir(), "geofrea-web-"));
  for (const n of ["hugo.toml", "i18n", "layouts", "assets", "static", "content", "synthetic_bundle"]) cpSync(join(web, n), join(d, n), { recursive: true });
  cpSync(join(web, "synthetic_bundle"), join(d, "bundle"), { recursive: true });
  return d;
}

test("every template key exists in every language", () => {
  assert.deepEqual(missingKeys(web), []);
});

test("removing a translation key is detected", () => {
  const d = workCopy();
  try {
    const f = join(d, "i18n", "pt-br.yaml");
    writeFileSync(f, readFileSync(f, "utf8").replace(/^banner_preview:\r?\n  other: .*\r?\n/m, ""));
    assert.deepEqual(missingKeys(d), ["pt-br.yaml: banner_preview"]);
  } finally { rmSync(d, { recursive: true, force: true }); }
});

test("the build gate fails when a translation key is removed", () => {
  const d = workCopy();
  try {
    const f = join(d, "i18n", "pt-br.yaml");
    writeFileSync(f, readFileSync(f, "utf8").replace(/^home_heading:\r?\n  other: .*\r?\n/m, ""));
    // Hugo alone falls back to the default language; the gate of `npm run build` is the checker.
    assert.throws(() => execFileSync("node", [join(web, "scripts", "check_i18n.mjs"), d], { stdio: "pipe" }), /status 1|Command failed/);
  } finally { rmSync(d, { recursive: true, force: true }); }
});

for (const base of ["/", "/GeoFREA/"]) {
  test(`clean build and valid links under ${base}`, () => {
    const d = workCopy();
    try {
      const out = hugo(["--baseURL", `https://example.org${base}`, "--destination", join(d, "public")], d);
      assert.doesNotMatch(out, /WARN|ERROR/);
      const { pages, checked, bad } = brokenLinks(join(d, "public"), base);
      assert.ok(pages >= 9);
      assert.ok(checked > 30, "the checker must see the references of minified html");
      assert.deepEqual(bad, []);
      assert.ok(existsSync(join(d, "public", "en", "countries", "xaa", "index.html")));
      assert.ok(!existsSync(join(d, "public", "en", "countries", "xcc")), "in_preparation has no page");
      for (const l of ["en", "pt-br"]) {
        const home = readFileSync(join(d, "public", l, "index.html"), "utf8");
        assert.doesNotMatch(home, /\[i18n\]/);
        assert.match(home, /role="?note"?/);
      }
    } finally { rmSync(d, { recursive: true, force: true }); }
  });
}

test("no template names a country", () => {
  const names = /XAA|XBB|XCC|Aurel|Borealis|Cendra|BRA\b|PRT\b|IND\b/;
  const walk = (d) => readdirSync(d, { withFileTypes: true }).flatMap((e) => e.isDirectory() ? walk(join(d, e.name)) : [join(d, e.name)]);
  for (const f of [...walk(join(web, "layouts")), ...walk(join(web, "content"))]) assert.doesNotMatch(readFileSync(f, "utf8"), names, f);
});
