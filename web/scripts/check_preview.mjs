// A preview carries no real data: the built site holds only HTML, CSS and sitemaps, no marker of the official round,
// and the banner on every page. Usage: node scripts/check_preview.mjs <public-dir>
import { existsSync, readFileSync, readdirSync, statSync } from "node:fs";
import { extname, join, resolve } from "node:path";

const ALLOWED = new Set([".html", ".css", ".xml", ".js", ".mjs"]);
const FORBIDDEN = [
  [/20261216T023657Z/, "identifier of the official round"],
  // a table id of the contract (`supply_gap_members`) is not an artifact; a file of the round (`supply_gap_members_BRA`, `outputs/`) is
  [/(supply_gap|fleet_risk|adaptive_expansion|climate_evaluation)_\w*_[A-Z]{3}\b|\boutputs\/|DATASET_INDEX|official_round|prereg/i, "name of a result artifact"],
  [/\.parquet|\.tif\b|\.geojson/i, "data file reference"],
  [/\b(BRA|PRT|IND)\b/, "code of a real country"],
];
const BANNER = /role="?note"?/;
// The files of a synthetic bundle (invented data, V3-10) may sit in `bundle/`, and only when its manifest says it is synthetic.
const BUNDLE_TYPES = new Set([".json", ".f32", ".i32", ".webp"]);
const isSyntheticBundle = (dir) => {
  const m = join(dir, "bundle", "manifest.json");
  try { return existsSync(m) && JSON.parse(readFileSync(m, "utf8")).bundle_kind === "synthetic"; } catch { return false; }
};

export function previewProblems(dir) {
  const problems = [];
  const synthetic = isSyntheticBundle(dir);
  const bundleDir = join(dir, "bundle");
  const walk = (d) => {
    for (const f of readdirSync(d)) {
      const p = join(d, f);
      if (statSync(p).isDirectory()) { walk(p); continue; }
      const ext = extname(p).toLowerCase();
      const inBundle = synthetic && p.startsWith(bundleDir) && BUNDLE_TYPES.has(ext);
      if (inBundle && ext !== ".json") continue; // invented binary layers: no text to scan
      if (inBundle && f === "manifest.json") { // its field names are the contract's; the values must say "no round"
        const m = JSON.parse(readFileSync(p, "utf8"));
        if (m.official_round !== null || m.code_commit !== null) problems.push(`${p}: a synthetic manifest names a round or a commit`);
        continue;
      }
      if (!ALLOWED.has(ext) && !inBundle) { problems.push(`${p}: file type ${ext || "(none)"} is not allowed in a preview`); continue; }
      const text = readFileSync(p, "utf8");
      for (const [re, why] of FORBIDDEN) if (re.test(text)) problems.push(`${p}: ${why}`);
      if (ext === ".html" && !/http-equiv="?refresh"?/i.test(text) && !BANNER.test(text)) problems.push(`${p}: banner missing`);
    }
  };
  walk(dir);
  return problems;
}

if (process.argv[1] && resolve(process.argv[1]).endsWith("check_preview.mjs")) {
  const problems = previewProblems(resolve(process.argv[2]));
  if (problems.length) { console.error(problems.join("\n")); process.exit(1); }
  console.log("preview check: only HTML, CSS, XML and scripts; no marker of real data; banner on every page");
}
