import { test } from "node:test";
import assert from "node:assert/strict";
import { existsSync, readFileSync, readdirSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { rows } from "../static/js/fleet-model.mjs";
import { potentialModel, chartScale, climateModel, LAND_SCENARIOS, CLIMATE_VARIABLES, formatTwh } from "../static/js/potential-model.mjs";

const web = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const synthetic = join(web, "synthetic_bundle");
const REAL = process.env.GEOFREA_REAL_BUNDLE ?? "D:/Douglas/DOUTORADO/GeoFREA_data/platform/20261216T023657Z-699973b1-bundle";
const read = (dir, f) => JSON.parse(readFileSync(join(dir, f), "utf8"));
const cell = (all, land, member, col) => all.find((r) => r.scenario === land && r.member === member)?.[col];

// Every number of the tab, compared with the cell of the bundle it comes from (T-R2).
function check(dir, iso, tech) {
  const tables = read(dir, `country_tables_${iso}.json`);
  const all = rows(tables, `potential_${tech}`);
  if (!all.length) return 0;
  const model = potentialModel(tables, tech);
  let n = 0;
  for (const land of LAND_SCENARIOS) {
    const r = model.rows.find((x) => x.land === land);
    assert.equal(r.area_km2, cell(all, land, "m0", "eligible_area_km2"));
    assert.equal(r.p_gw, cell(all, land, "m0", "P_GW"));
    assert.equal(r.e_twh, cell(all, land, "m0", "E_TWh"));
    assert.equal(r.cf, cell(all, land, "m0", "cf_energy_weighted"));
    const es = all.filter((x) => x.scenario === land && x.member !== "m0").map((x) => x.E_TWh);
    assert.equal(r.e_min, Math.min(...es));
    assert.equal(r.e_max, Math.max(...es));
    assert.equal(r.n_members, es.length);
    n += 5;
  }
  return n;
}

test("synthetic: potential totals equal the table cells", () => {
  let n = 0;
  for (const iso of ["XAA", "XBB"]) for (const tech of ["solar", "wind"]) n += check(synthetic, iso, tech);
  assert.ok(n > 0);
});

test("real bundle: potential totals equal the table cells (3 countries x 2 techs x 3 land scenarios)", { skip: !existsSync(REAL) }, () => {
  let n = 0;
  for (const iso of ["BRA", "PRT", "IND"]) for (const tech of ["solar", "wind"]) n += check(REAL, iso, tech);
  assert.equal(n, 3 * 2 * 3 * 5);
});

test("chart scale covers the largest value and the land scenarios are ordered", () => {
  const m = potentialModel(read(synthetic, "country_tables_XAA.json"), "solar");
  const { hi } = chartScale(m);
  for (const r of m.rows) assert.ok(r.e_max <= hi && r.e_twh <= hi && r.e_min <= r.e_twh + 1e9);
  assert.ok(m.rows[0].e_twh < m.rows[1].e_twh && m.rows[1].e_twh < m.rows[2].e_twh);
  assert.equal(formatTwh(null), "--");
});

test("a country without the table is unavailable, not zero", () => {
  const m = potentialModel({ tables: [] }, "wind");
  assert.equal(m.available, false);
  assert.ok(m.rows.every((r) => r.e_twh === null));
});

function figuresOf(dir) {
  return readdirSync(dir).filter((f) => /^climate_figures_.*\.json$/.test(f));
}
function checkFigures(dir) {
  const files = figuresOf(dir);
  assert.ok(files.length > 0);
  for (const f of files) {
    const doc = read(dir, f);
    const figs = climateModel(doc);
    assert.deepEqual(figs.map((x) => x.variable), CLIMATE_VARIABLES);
    for (const fig of figs) {
      assert.ok(existsSync(join(dir, fig.file)), fig.file);
      assert.ok(fig.sensitivity_window && fig.windows.includes(fig.sensitivity_window));
    }
  }
}
test("synthetic: every climate figure is in its index with the sensitivity window", () => checkFigures(synthetic));
test("real bundle: every climate figure is in its index", { skip: !existsSync(REAL) }, () => checkFigures(REAL));

test("every climate image has alt text built from the page strings and an attribution in the manifest", () => {
  const en = readFileSync(join(web, "i18n", "en.yaml"), "utf8"), pt = readFileSync(join(web, "i18n", "pt-br.yaml"), "utf8");
  for (const y of [en, pt]) {
    const alt = y.match(/clim_alt:\s+other: "([^"]+)"/)[1];
    assert.ok(alt.includes("{variable}") && alt.includes("{country}"));
  }
  for (const dir of [synthetic, ...(existsSync(REAL) ? [REAL] : [])]) {
    const manifest = read(dir, "manifest.json");
    const images = manifest.files.filter((f) => f.path.endsWith(".webp"));
    assert.ok(images.length > 0);
    for (const f of images) assert.ok(f.attribution && f.attribution.length > 0, f.path);
  }
});
