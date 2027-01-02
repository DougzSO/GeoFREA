// Pure model of the Cost tab: presets, the address, the fixed scales and the curve, against the F6 reference values.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import {
  parametersFrom, overridesOf, presetName, isExploratory, colourScales, differenceLayer, curveScale, curvePoints, readAtCost, formatParam,
  supplyCurve, presetOf, nominalOf, lcoeCells,
} from "../static/js/cost-model.mjs";

const web = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const V = JSON.parse(readFileSync(join(web, "tests", "fixtures", "lcoe_reference_vectors.json"), "utf8"));
const registered = Object.entries(V.ranges).map(([name, [minimum, maximum]]) => ({ name, nominal: V.parameters[0][name], minimum, maximum }));
const fixed = { opex_var_usd_per_mwh: V.parameters[0].opex_var_usd_per_mwh, reference_project_mw: V.parameters[0].reference_project_mw };
const cells = { cf: V.cells.cf, dist: V.cells.dist_sub_km, low: V.cells.degradation_low, high: V.cells.degradation_high };
const rel = (a, b) => Math.abs(a - b) / Math.max(Math.abs(b), 1e-300);

test("the three presets are recognised and any other set is the user's own", () => {
  for (const id of ["S00", "S15", "S16"]) assert.equal(presetName(presetOf(registered, fixed, id), registered, fixed), id);
  const p = { ...nominalOf(registered, fixed), capex_usd_per_kw: V.ranges.capex_usd_per_kw[0] + 1 };
  assert.equal(presetName(p, registered, fixed), "custom");
  assert.equal(isExploratory(nominalOf(registered, fixed), registered, fixed), false);
  assert.equal(isExploratory(p, registered, fixed), true);
});

test("the address carries only what differs from the central case and comes back the same", () => {
  const p = presetOf(registered, fixed, "S16"), o = overridesOf(p, registered, fixed);
  assert.ok(Object.keys(o).length > 0 && Object.keys(o).length <= 8);
  assert.deepEqual(parametersFrom(registered, fixed, o).p, p);
  assert.deepEqual(overridesOf(nominalOf(registered, fixed), registered, fixed), {});
});

test("a value outside the registered range, without a range or not a whole lifetime is refused and reported, never used", () => {
  const { p, rejected } = parametersFrom(registered, fixed, { capex_usd_per_kw: V.ranges.capex_usd_per_kw[1] + 1, lifetime_years: 25.5, unknown_name: 3, discount_rate: Number.NaN });
  assert.deepEqual(rejected.sort(), ["capex_usd_per_kw", "discount_rate", "lifetime_years", "unknown_name"]);
  assert.deepEqual(p, nominalOf(registered, fixed));
  assert.deepEqual(parametersFrom(registered.filter((r) => r.name !== "bay_cost_usd"), fixed, { bay_cost_usd: 1 }).rejected, ["bay_cost_usd"]);
});

test("the scales are fixed by the limits: S15 gives the bottom, S16 the top, and the difference is symmetric", () => {
  const sc = colourScales(cells, registered, fixed);
  const s15 = lcoeCells(cells.cf, cells.dist, cells.low, cells.high, presetOf(registered, fixed, "S15"));
  assert.equal(sc.lcoe[0], Math.min(...s15.filter(Number.isFinite)));
  assert.ok(sc.lcoe[1] > sc.lcoe[0]);
  assert.equal(sc.diff[0], -sc.diff[1]);
  assert.ok(sc.diff[1] > 0);
  const unchanged = differenceLayer(sc.central, sc.central);
  assert.ok(unchanged.every((v) => v === 0 || Number.isNaN(v)));
  // the scale does not move with the parameters: same cells and limits, same result
  assert.deepEqual(colourScales(cells, registered, fixed).lcoe, sc.lcoe);
});

test("the curve points of S00, S15 and S16 follow the F6 curves within the tolerance of the plan (1% of the national total at each step)", () => {
  const curves = Object.fromEntries(["S00", "S15", "S16"].map((id) => [id, supplyCurve(V.bins, V.parameters[V.labels.indexOf(id)])]));
  const scale = curveScale(curves.S16, curves.S15);
  assert.ok(scale.xMax > 0 && scale.yMax > 0);
  for (const id of ["S00", "S15", "S16"]) {
    const want = V.curves[id], pts = curvePoints(curves[id], scale.xMax, 200);
    for (const [x, twh] of pts) {
      let lo = 0; while (lo < want.lcoe.length && want.lcoe[lo] <= x) lo++;
      const expected = lo === 0 ? 0 : want.cum_twh[lo - 1];
      assert.ok(Math.abs(twh - expected) <= 0.01 * want.cum_twh[want.cum_twh.length - 1], `${id} at ${x}`);
    }
    for (let i = 1; i < pts.length; i++) assert.ok(pts[i][1] >= pts[i - 1][1], "the curve never falls");
  }
});

test("reading the curve at a cost: empty or invalid input gives no reading, a cost gives energy and capacity, nothing is judged", () => {
  const c = supplyCurve(V.bins, V.parameters[0]);
  for (const bad of ["", "  ", "abc", "-3", "Infinity", undefined]) assert.equal(readAtCost(c, bad), null);
  const top = readAtCost(c, "1e9");
  assert.equal(top.twh, c.total.twh);
  assert.equal(readAtCost(c, "0").cost, 0);
  assert.deepEqual(Object.keys(readAtCost(c, "50")).sort(), ["cost", "gw", "twh"]);
});

test("values are shown in the unit the reader sees", () => {
  assert.equal(formatParam("discount_rate", 0.065), "6.5%");
  assert.equal(formatParam("capex_usd_per_kw", 1234.4), "1,234");
  assert.equal(formatParam("lifetime_years", 30), "30");
  assert.equal(formatParam("capex_usd_per_kw", Number.NaN), "--");
});
