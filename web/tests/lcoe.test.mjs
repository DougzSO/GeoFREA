import { test } from "node:test";
import assert from "node:assert/strict";
import { existsSync, readFileSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import {
  annuity, energyAnnuity, lcoeReduced, lcoeCells, lcoeChecked, supplyCurve, availableAt, checkParameters, presetOf, nominalOf,
  KernelInputError, HOURS,
} from "../static/js/lcoe-kernel.mjs";

const web = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const V = JSON.parse(readFileSync(join(web, "tests", "fixtures", "lcoe_reference_vectors.json"), "utf8"));
const REAL = process.env.GEOFREA_REAL_BUNDLE ?? "D:/Douglas/DOUTORADO/GeoFREA_data/platform/20261216T023657Z-699973b1-bundle";
const rel = (a, b) => (a === b ? 0 : Math.abs(a - b) / Math.max(Math.abs(b), 1e-300));

// The registered list of the vectors: nominal of the first set and the ranges of the generator.
const registered = Object.entries(V.ranges).map(([name, [minimum, maximum]]) => ({ name, nominal: V.parameters[0][name], minimum, maximum }));
const fixed = { opex_var_usd_per_mwh: V.parameters[0].opex_var_usd_per_mwh, reference_project_mw: V.parameters[0].reference_project_mw };

// Largest relative difference of an LCOE function to the Python kernel over every cell and parameter set of the vectors.
function maxDiff(fn) {
  let worst = 0;
  V.parameters.forEach((p, i) => {
    V.cells.cf.forEach((cf, j) => {
      worst = Math.max(worst, rel(fn(cf, V.cells.dist_sub_km[j], V.cells.degradation_low[j], V.cells.degradation_high[j], p), V.lcoe[i][j]));
    });
  });
  return worst;
}

test("the reduced LCOE matches the kernel of F6 in every vector within 1e-9", () => {
  assert.ok(maxDiff(lcoeReduced) <= 1e-9, `largest relative difference ${maxDiff(lcoeReduced)}`);
});

test("an error in the degradation term is caught by the same comparison", () => {
  // The same formula with the weight of the degradation bounds ignored (d = low): the vectors must reject it.
  const broken = (cf, dist, low, high, p) => lcoeReduced(cf, dist, low, high, { ...p, degradation_weight: 0 });
  assert.ok(maxDiff(broken) > 1e-9, "the comparison is blind to the degradation term");
  const wrongSign = (cf, dist, low, high, p) => lcoeReduced(cf, dist, -low, -high, p);
  assert.ok(maxDiff(wrongSign) > 1e-9);
});

test("lcoeCells repeats lcoeReduced and the presets of the vectors are S00, S15 and S16 of F6", () => {
  const p = V.parameters[V.labels.indexOf("S16")];
  const all = lcoeCells(V.cells.cf, V.cells.dist_sub_km, V.cells.degradation_low, V.cells.degradation_high, p);
  all.forEach((v, j) => assert.equal(v, lcoeReduced(V.cells.cf[j], V.cells.dist_sub_km[j], V.cells.degradation_low[j], V.cells.degradation_high[j], p)));
  for (const id of ["S00", "S15", "S16"]) {
    const want = V.parameters[V.labels.indexOf(id)], got = presetOf(registered, fixed, id);
    for (const k of Object.keys(V.ranges)) assert.equal(got[k], want[k], `${id} ${k}`);
  }
  assert.deepEqual(nominalOf(registered, fixed).capex_usd_per_kw, V.parameters[0].capex_usd_per_kw);
});

test("the limits: zero rate, zero degradation, zero energy", () => {
  assert.equal(annuity(0, 25), 25);
  assert.ok(rel(annuity(1e-12, 25), 25) < 1e-9);
  assert.equal(energyAnnuity(0, 0, 25), 25);
  assert.ok(rel(energyAnnuity(1e-12, 0, 25), 25) < 1e-9);
  let direct = 0; for (let t = 1; t <= 30; t++) direct += (1 - 0.004) ** (t - 1) / 1.06 ** t;
  assert.ok(rel(energyAnnuity(0.06, 0.004, 30), direct) < 1e-13);
  const p = V.parameters[0];
  assert.equal(lcoeReduced(0, 10, 0.004, 0.006, p), Infinity);
  assert.equal(lcoeReduced(-0.1, 10, 0.004, 0.006, p), Infinity);
  assert.equal(lcoeReduced(Number.NaN, 10, 0.004, 0.006, p), Infinity);
  assert.ok(Number.isFinite(lcoeReduced(0.2, 10, 0.004, 0.006, p)));
});

test("the supply curve of the bins repeats the curves of the vectors", () => {
  for (const id of ["S00", "S15", "S16"]) {
    const c = supplyCurve(V.bins, V.parameters[V.labels.indexOf(id)]), want = V.curves[id];
    assert.equal(c.lcoe.length, want.lcoe.length);
    for (let i = 0; i < c.lcoe.length; i++) {
      assert.ok(rel(c.lcoe[i], want.lcoe[i]) <= 1e-9 && rel(c.cumGw[i], want.cum_gw[i]) <= 1e-9 && rel(c.cumTwh[i], want.cum_twh[i]) <= 1e-9, `${id} step ${i}`);
    }
  }
  const c = supplyCurve(V.bins, V.parameters[V.labels.indexOf("S00")]);
  assert.deepEqual(availableAt(c, -1), { gw: 0, twh: 0 });
  assert.equal(availableAt(c, 1e9).twh, c.total.twh);
  const mid = c.lcoe[Math.floor(c.lcoe.length / 2)];
  assert.ok(availableAt(c, mid).twh > 0 && availableAt(c, mid).twh < c.total.twh);
  assert.ok(availableAt(supplyCurve(V.bins, V.parameters[V.labels.indexOf("S15")]), 60).twh >= availableAt(c, 60).twh); // cheaper assumptions supply at least as much
});

test("inputs outside the registered range, without a range, not whole or not finite are refused", () => {
  const ok = presetOf(registered, fixed, "S00");
  assert.doesNotThrow(() => checkParameters(ok, registered));
  const refused = (mutate, registry = registered) => assert.throws(() => checkParameters(mutate({ ...ok }), registry), KernelInputError);
  refused((p) => { p.capex_usd_per_kw = V.ranges.capex_usd_per_kw[1] + 1; return p; });
  refused((p) => { p.discount_rate = V.ranges.discount_rate[0] - 0.001; return p; });
  refused((p) => { p.lifetime_years = 25.5; return p; });
  refused((p) => { p.lifetime_years = 0; return p; });
  refused((p) => { p.capex_usd_per_kw = Number.NaN; return p; });
  refused((p) => { p.bay_cost_usd = Infinity; return p; });
  refused((p) => { delete p.tortuosity_grid; return p; });
  refused((p) => { p.reference_project_mw = 0; return p; });
  refused((p) => p, registered.filter((r) => r.name !== "bay_cost_usd")); // no range for this parameter in the country
  assert.throws(() => presetOf(registered, fixed, "S99"), KernelInputError);
  assert.throws(() => lcoeChecked({ cf: [0.2], dist: [1], low: [0.004] }, ok, registered), KernelInputError);
});

test("the edge of the range is allowed", () => {
  for (const id of ["S15", "S16"]) assert.doesNotThrow(() => checkParameters(presetOf(registered, fixed, id), registered));
});

function realLayer(iso, tech, name) {
  const doc = JSON.parse(readFileSync(join(REAL, `cell_layers_${iso}_${tech}.json`), "utf8"));
  const l = doc.layers.find((x) => x.name === name), b = readFileSync(join(REAL, l.file));
  return new Float32Array(b.buffer.slice(b.byteOffset, b.byteOffset + b.byteLength));
}

test("real bundle: the national cells give ordered, finite costs under the three presets, and the time is recorded", { skip: !existsSync(join(REAL, "cell_layers_BRA_solar.json")) }, () => {
  const params = JSON.parse(readFileSync(join(REAL, "parameters.json"), "utf8")).countries;
  for (const [iso, tech] of [["BRA", "solar"], ["BRA", "wind"], ["PRT", "solar"], ["IND", "wind"]]) {
    const reg = params[iso].filter((r) => r.technology === tech);
    const cells = { cf: realLayer(iso, tech, "cf_m0"), dist: realLayer(iso, tech, "dist_sub_km"), low: realLayer(iso, tech, "degradation_low"), high: realLayer(iso, tech, "degradation_high") };
    const [s00, s15, s16] = ["S00", "S15", "S16"].map((id) => lcoeChecked(cells, presetOf(reg, fixed, id), reg));
    for (let i = 0; i < s00.length; i++) {
      if (!(cells.cf[i] > 0)) continue;
      assert.ok(Number.isFinite(s00[i]) && s00[i] > 0);
      assert.ok(s15[i] <= s00[i] * (1 + 1e-12) && s00[i] <= s16[i] * (1 + 1e-12), `${iso} ${tech} cell ${i}`);
    }
    const t0 = performance.now();
    for (let k = 0; k < 5; k++) lcoeCells(cells.cf, cells.dist, cells.low, cells.high, presetOf(reg, fixed, "S00"));
    const ms = (performance.now() - t0) / 5;
    console.log(`lcoe time ${iso} ${tech}: ${cells.cf.length} cells, ${ms.toFixed(1)} ms per evaluation`);
    assert.ok(ms < 1000);
  }
});
