import { test } from "node:test";
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { previewProblems } from "../scripts/check_preview.mjs";

const web = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const tmp = () => mkdtempSync(join(tmpdir(), "geofrea-prev-"));
const page = (body, banner = true) => `<!doctype html><body>${banner ? '<div class=banner role=note>x</div>' : ""}${body}</body>`;

function site(files) {
  const d = tmp();
  for (const [n, c] of Object.entries(files)) { mkdirSync(dirname(join(d, n)), { recursive: true }); writeFileSync(join(d, n), c); }
  return d;
}

test("a clean synthetic site passes", () => {
  const d = site({ "index.html": page("<p>ok</p>"), "css/a.css": "a{}", "sitemap.xml": "<x/>" });
  try { assert.deepEqual(previewProblems(d), []); } finally { rmSync(d, { recursive: true, force: true }); }
});

for (const [name, files, re] of [
  ["official round identifier", { "index.html": page("20261216T023657Z") }, /official round/],
  ["result artifact name", { "index.html": page("supply_gap_members_XYZ.parquet") }, /result artifact/],
  ["data file reference", { "index.html": page('<a href="x.parquet">x</a>') }, /data file/],
  ["real country code", { "index.html": page("BRA") }, /real country/],
  ["data file type", { "index.html": page("ok"), "d.json": "{}" }, /not allowed/],
  ["missing banner", { "index.html": page("ok", false) }, /banner missing/],
]) {
  test(`the check fails for ${name}`, () => {
    const d = site(files);
    try { assert.match(previewProblems(d).join("\n"), re); } finally { rmSync(d, { recursive: true, force: true }); }
  });
}

test("the files of a synthetic bundle are allowed under bundle/, a real one is not", () => {
  const ok = { "index.html": page("ok"), "bundle/manifest.json": '{"bundle_kind":"synthetic","official_round":null,"code_commit":null}', "bundle/a.json": "{}", "bundle/a.f32": "xxxx" };
  const d = site(ok);
  try { assert.deepEqual(previewProblems(d), []); } finally { rmSync(d, { recursive: true, force: true }); }
  const real = site({ ...ok, "bundle/manifest.json": '{"bundle_kind":"real","official_round":"r","code_commit":"c"}' });
  try { assert.match(previewProblems(real).join("\n"), /not allowed/); } finally { rmSync(real, { recursive: true, force: true }); }
  const named = site({ ...ok, "bundle/manifest.json": '{"bundle_kind":"synthetic","official_round":"r","code_commit":null}' });
  try { assert.match(previewProblems(named).join("\n"), /names a round/); } finally { rmSync(named, { recursive: true, force: true }); }
  const elsewhere = site({ ...ok, "other/a.f32": "xxxx" });
  try { assert.match(previewProblems(elsewhere).join("\n"), /not allowed/); } finally { rmSync(elsewhere, { recursive: true, force: true }); }
});

test("a redirect page needs no banner", () => {
  const d = site({ "index.html": '<!doctype html><meta http-equiv="refresh" content="0; url=/en/">' });
  try { assert.deepEqual(previewProblems(d), []); } finally { rmSync(d, { recursive: true, force: true }); }
});

const canExport = existsSync(join(web, "preview"));

test("exported preview repository builds and passes the preview check", { skip: !canExport }, () => {
  const d = join(tmp(), "out");
  try {
    execFileSync("node", [join(web, "scripts", "export_preview.mjs"), d], { stdio: "pipe" });
    for (const f of [".github/workflows/pages.yml", "LICENSE", "README.md", "versions.json", "synthetic_bundle/registry.json"]) assert.ok(existsSync(join(d, f)), f);
    assert.ok(!existsSync(join(d, "bundle")) && !existsSync(join(d, "public")));
    assert.ok(!existsSync(join(d, "scripts", "export_preview.mjs")));
    const wf = readFileSync(join(d, ".github/workflows/pages.yml"), "utf8");
    assert.match(wf, /workflow_dispatch/);
    assert.doesNotMatch(wf, /\n\s+push:|pull_request/);
    execFileSync("node", ["scripts/use_bundle.mjs", "synthetic"], { cwd: d, stdio: "pipe" });
    execFileSync("hugo", ["--minify", "--panicOnWarning", "--baseURL", "https://example.org/GeoFREA-platform/"], { cwd: d, stdio: "pipe" });
    execFileSync("node", ["scripts/check_preview.mjs", "public"], { cwd: d, stdio: "pipe" });
    execFileSync("node", ["scripts/check_links.mjs", "public", "/GeoFREA-platform/"], { cwd: d, stdio: "pipe" });
  } finally { rmSync(dirname(d), { recursive: true, force: true }); }
});

test("export refuses a non-empty folder", { skip: !canExport }, () => {
  const d = site({ "a.txt": "x" });
  try { assert.throws(() => execFileSync("node", [join(web, "scripts", "export_preview.mjs"), d], { stdio: "pipe" })); }
  finally { rmSync(d, { recursive: true, force: true }); }
});
