import { test } from "node:test";
import assert from "node:assert/strict";
import { existsSync, readFileSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { rows, overviewModel, fleetModel, hydroModel, classOf, SELECTIONS, SCENARIOS, REGION_CLASSES, formatTwh } from "../static/js/fleet-model.mjs";

const web = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const synthetic = join(web, "synthetic_bundle");
// The real bundle is read only when it exists on this machine (never in CI); nothing from it is written anywhere.
const REAL = process.env.GEOFREA_REAL_BUNDLE ?? "D:/Douglas/DOUTORADO/GeoFREA_data/platform/20261216T023657Z-699973b1-bundle";
const read = (dir, f) => JSON.parse(readFileSync(join(dir, f), "utf8"));
const tableCell = (tables, id, where, col) => {
  const r = rows(tables, id).find((x) => Object.entries(where).every(([k, v]) => x[k] === v));
  return r ? r[col] : undefined;
};
const isZeroText = (t) => /^[+-]?0(\.0+)?( ?(%|TWh|MW))?$/.test(t);

// Compares every number the two tabs would display with the cell of the bundle it comes from.
function checkCountry(dir, iso) {
  const tables = read(dir, `country_tables_${iso}.json`);
  const regionsDoc = existsSync(join(dir, `regions_${iso}.json`)) ? read(dir, `regions_${iso}.json`) : null;
  const world = read(dir, "world_metric.json").countries[iso];
  let compared = 0;
  const same = (shown, cell, what) => {
    compared++;
    if (cell === null || cell === undefined) assert.equal(shown, null, `${iso} ${what}: a null cell is shown as null`);
    else assert.equal(shown, cell, `${iso} ${what}`);
  };
  for (const sel of SELECTIONS) {
    const ov = overviewModel(tables, sel);
    const ens0 = rows(tables, "supply_gap_ensemble").find((r) => r.technology === sel && r.scenario === "F0");
    if (!ov.evaluable) { assert.ok(!ens0 || rows(tables, "supply_gap_country").find((r) => r.technology === sel && r.scenario === "F0")?.status !== "evaluable"); continue; }
    const f = Object.fromEntries(ov.figures.map((x) => [x.id, x]));
    same(f.change.raw, ens0.delta_e_relative, `${sel} overview change`);
    same(f.negative.raw, ens0.share_negative, `${sel} overview share negative`);
    same(f.deficit.raw, ens0.national_deficit_mwh_yr, `${sel} overview deficit`);
    same(f.reference.raw, ens0.e_ref_mwh_yr, `${sel} overview reference energy`);
    same(f.coverage.raw, tableCell(tables, "supply_gap_coverage", { technology: sel, scenario: "F0", coverage_class: "included" }, "share_capacity"), `${sel} overview coverage`);
    same(f.worst.raw, ens0.delta_e_worst_mwh_yr / ens0.e_ref_mwh_yr, `${sel} overview worst`);
    for (const x of ov.figures) if (x.raw === null) assert.equal(x.text, "--", `${iso} ${sel} ${x.id}: null is shown as --`);
    // the class of the sentence is the class of the world map
    if (world?.[sel]?.status === "value") { assert.equal(ov.cls, world[sel].class, `${iso} ${sel} class`); same(f.change.raw, world[sel].value, `${sel} world value`); }
    assert.equal(ov.sentences.length, 3);
    for (const scenario of SCENARIOS) {
      const fm = fleetModel(tables, regionsDoc, sel, scenario);
      if (!fm.evaluable) continue;
      const ens = rows(tables, "supply_gap_ensemble").find((r) => r.technology === sel && r.scenario === scenario);
      same(fm.ensemble.raw, ens.delta_e_relative, `${sel} ${scenario} ensemble`);
      same(fm.national.raw, ens.national_deficit_mwh_yr, `${sel} ${scenario} national deficit`);
      same(fm.sumRegional.raw, ens.sum_regional_deficits_mwh_yr, `${sel} ${scenario} sum of regional deficits`);
      if (fm.national.raw !== null && fm.sumRegional.raw !== null) assert.ok(fm.difference.raw >= -1e-6 * Math.max(1, fm.sumRegional.raw), `${iso} ${sel} ${scenario}: regional deficits are not smaller than the national one`);
      const memberRows = rows(tables, "supply_gap_members").filter((r) => r.technology === sel && r.scenario === scenario);
      assert.equal(fm.members.length, memberRows.length);
      fm.members.forEach((m, i) => same(m.raw, memberRows[i].delta_e_relative, `${sel} ${scenario} member ${m.label}`));
      const regionRows = rows(tables, "supply_gap_regions").filter((r) => r.technology === sel && r.scenario === scenario);
      assert.equal(fm.regions.length, regionRows.length, "every region is in the list, drawn or not");
      fm.regions.forEach((r, i) => {
        const c = regionRows[i];
        same(r.deficit, c.regional_deficit_mwh_yr, `${sel} ${scenario} ${r.gid} deficit`);
        same(r.cls, REGION_CLASSES.includes(c.regional_class) ? c.regional_class : null, `${sel} ${scenario} ${r.gid} class`);
        if (r.value !== null) same(r.value, c.delta_e_net_mwh_yr / c.e_ref_mwh_yr, `${sel} ${scenario} ${r.gid} change`);
        if (r.deficit === null) assert.equal(r.deficitText, "--");
        if (!r.drawn) assert.ok(fm.missingOutline.includes(r), "a region without outline is listed, not dropped");
      });
      for (const v of [fm.ensemble, fm.median, fm.national, fm.sumRegional, fm.difference]) if (v.raw === null) assert.equal(v.text, "--");
      if (sel === "solar_wind") assert.ok(fm.regions.every((r) => r.cls === null), "a sum of two technologies has no regional class");
      assert.equal(new Set(fm.members.map((m) => m.label)).size, fm.members.length, "one dot per member");
    }
  }
  const h = hydroModel(tables);
  const comp = rows(tables, "fleet_risk_components").find((r) => r.technology === "hydro");
  if (comp.status === "evaluable") {
    const src = rows(tables, "fleet_risk_country").filter((r) => r.technology === "hydro");
    assert.equal(h.state, "value"); assert.equal(h.members.length, src.length);
    h.members.forEach((m, i) => same(m.raw, src[i].s_country, `hydro member ${m.label}`));
  } else { assert.equal(h.state, "not_evaluable"); assert.equal(h.reason, comp.reason); assert.ok(h.reason, `${iso}: the reason why hydro is not evaluable is in the bundle`); }
  return compared;
}

test("every displayed number of the two tabs equals its cell in the synthetic bundle, four scenarios, two countries", () => {
  let n = 0;
  for (const iso of ["XAA", "XBB"]) n += checkCountry(synthetic, iso);
  assert.ok(n > 200, `compared ${n} numbers`);
});

test("every displayed number equals its cell in the real bundle of BRA, IND and PRT (only where the bundle exists locally)", { skip: !existsSync(join(REAL, "manifest.json")) }, () => {
  let n = 0;
  for (const iso of ["BRA", "IND", "PRT"]) n += checkCountry(REAL, iso);
  assert.ok(n > 500, `compared ${n} numbers`);
});

test("a null is shown as --, a real zero as zero, and the sentence says which", () => {
  const mk = (deficit) => ({
    tables: [
      { id: "supply_gap_country", columns: ["technology", "scenario", "status", "reason"].map((name) => ({ name })), rows: [["solar", "F0", "evaluable", null]] },
      { id: "supply_gap_ensemble", columns: ["technology", "scenario", "delta_e_relative", "delta_e_worst_mwh_yr", "e_ref_mwh_yr", "share_negative", "share_positive", "n_members_found", "n_members_expected", "national_deficit_mwh_yr"].map((name) => ({ name })), rows: [["solar", "F0", -0.02, -500, 10000, 0.8, 0.2, 15, 15, deficit]] },
      { id: "supply_gap_coverage", columns: ["technology", "scenario", "coverage_class", "share_capacity"].map((name) => ({ name })), rows: [["solar", "F0", "included", null]] },
    ],
  });
  const zero = overviewModel(mk(0), "solar"), missing = overviewModel(mk(null), "solar");
  const get = (m, id) => m.figures.find((f) => f.id === id);
  assert.equal(get(zero, "deficit").text, "0.00 TWh"); assert.equal(get(zero, "deficit").raw, 0);
  assert.equal(get(missing, "deficit").text, "--"); assert.equal(get(missing, "deficit").raw, null);
  assert.equal(get(missing, "coverage").text, "--");
  assert.equal(zero.sentences[2].key, "ov_s3_none");
  assert.equal(missing.sentences[2].key, "ov_s3_unknown");
  assert.equal(missing.sentences[1].key, "ov_s2_unknown", "a missing coverage is said to be unavailable, never shown as zero");
  assert.ok(!isZeroText(get(missing, "deficit").text));
  assert.equal(formatTwh(null), "--");
});

test("the class of a sentence follows the rule of two thirds and unanimity", () => {
  assert.equal(classOf(1, 0), "loss_all"); assert.equal(classOf(10 / 15, 5 / 15), "loss_most"); assert.equal(classOf(9 / 15, 6 / 15), "mixed");
  assert.equal(classOf(6 / 15, 9 / 15), "mixed"); assert.equal(classOf(5 / 15, 10 / 15), "gain_most"); assert.equal(classOf(0, 1), "gain_all");
  assert.equal(classOf(null, null), "not_evaluable");
});

test("hydro says why it is not evaluable, and a missing block is said to be missing", () => {
  const tables = { tables: [{ id: "fleet_risk_components", columns: ["technology", "status", "reason", "capacity_operating_mw"].map((name) => ({ name })), rows: [["hydro", "not_evaluable", "no_registered_association_limit", 400]] }] };
  const h = hydroModel(tables);
  assert.deepEqual([h.state, h.reason], ["not_evaluable", "no_registered_association_limit"]);
  assert.equal(hydroModel({ tables: [] }).state, "absent");
});

test("a region with no outline stays in the list and is named, and the regional class is the one of the table", () => {
  const tables = read(synthetic, "country_tables_XAA.json"), regions = read(synthetic, "regions_XAA.json");
  const fm = fleetModel(tables, regions, "solar", "F0");
  assert.equal(fm.regions.length, 4);
  assert.deepEqual(fm.missingOutline.map((r) => r.gid), ["XAA.4_1"]);
  assert.ok(fm.classed);
  const noClass = fleetModel(tables, regions, "solar", "F3").regions.find((r) => r.gid === "XAA.3_1");
  assert.equal(noClass.cls, null, "a null class is not turned into a class");
});

test("the sentence templates only use variables the model provides, in both languages", () => {
  const provided = new Set(["value", "found", "expected", "neg", "pos", "coverage", "deficit"]);
  for (const lang of ["en", "pt-br"]) {
    const text = readFileSync(join(web, "i18n", `${lang}.yaml`), "utf8");
    for (const m of text.matchAll(/^(ov_s\w+):\s*\n\s+other:\s*"(.*)"/gm)) for (const v of m[2].matchAll(/\{(\w+)\}/g)) assert.ok(provided.has(v[1]), `${lang} ${m[1]} uses {${v[1]}}`);
  }
});
