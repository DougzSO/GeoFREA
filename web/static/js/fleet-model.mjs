// Pure model of the tabs Overview and Fleet and gap (V3-11): every displayed number is read from the tables of the bundle, never typed.
// A null is shown as "--", never as zero; a real zero is shown as zero. No DOM, so it runs in tests.
import { formatValue, formatShare } from "./worldmap-model.mjs";

export const REGION_CLASSES = ["favourable", "adverse", "indeterminate"];
export const REGION_CLASS_TOKEN = { favourable: "--class-gain-all", adverse: "--class-loss-all", indeterminate: "--class-mixed" };
export const SELECTIONS = ["solar_wind", "solar", "wind"];
export const SCENARIOS = ["F0", "F1", "F2", "F3"];

// Rows of a table as objects; an absent table is an empty list.
export function rows(tables, id) {
  const t = tables?.tables?.find((x) => x.id === id);
  if (!t) return [];
  const names = t.columns.map((c) => c.name);
  return t.rows.map((r) => Object.fromEntries(names.map((n, i) => [n, r[i]])));
}
const isNum = (v) => typeof v === "number" && Number.isFinite(v);
const num = (v) => (isNum(v) ? v : null);
export const formatTwh = (mwh) => (isNum(mwh) ? `${(mwh / 1e6).toFixed(2)} TWh` : "--");
export const formatMw = (mw) => (isNum(mw) ? `${Math.round(mw).toLocaleString("en-US")} MW` : "--");
export const formatPlain = (v, d = 2) => (isNum(v) ? v.toFixed(d) : "--");

// Class of a share pair, rule U-09 (two thirds, unanimity): the same rule as the world map, applied to the tables.
export function classOf(neg, pos) {
  if (!isNum(neg) || !isNum(pos)) return "not_evaluable";
  const t = 2 / 3 - 1e-9;
  if (neg >= 1 - 1e-9) return "loss_all";
  if (neg >= t) return "loss_most";
  if (pos >= 1 - 1e-9) return "gain_all";
  if (pos >= t) return "gain_most";
  return "mixed";
}
const one = (list, where) => list.find((r) => Object.entries(where).every(([k, v]) => r[k] === v)) ?? null;

// -- Overview ---------------------------------------------------------------------------------------------------------------------------
// Six figures and three sentences for one selection, scenario F0. Each figure: { id, raw, text, unit }.
export function overviewModel(tables, selection) {
  const ens = one(rows(tables, "supply_gap_ensemble"), { technology: selection, scenario: "F0" });
  const cov = one(rows(tables, "supply_gap_coverage"), { technology: selection, scenario: "F0", coverage_class: "included" });
  const country = one(rows(tables, "supply_gap_country"), { technology: selection, scenario: "F0" });
  if (!ens || !country || country.status !== "evaluable") {
    return { selection, evaluable: false, reason: country?.reason ?? null, figures: [], sentences: [{ key: "ov_s_not_evaluable", vars: {} }], cls: "not_evaluable" };
  }
  const worst = isNum(ens.delta_e_worst_mwh_yr) && isNum(ens.e_ref_mwh_yr) && ens.e_ref_mwh_yr > 0 ? ens.delta_e_worst_mwh_yr / ens.e_ref_mwh_yr : null;
  const found = num(ens.n_members_found), expected = num(ens.n_members_expected);
  const cls = classOf(ens.share_negative, ens.share_positive);
  const figures = [
    { id: "change", raw: num(ens.delta_e_relative), text: formatValue(num(ens.delta_e_relative)), unit: "%" },
    { id: "worst", raw: worst, text: formatValue(worst), unit: "%" },
    { id: "negative", raw: num(ens.share_negative), text: formatShare(num(ens.share_negative)), unit: "share" },
    { id: "coverage", raw: num(cov?.share_capacity), text: formatShare(num(cov?.share_capacity)), unit: "share" },
    { id: "deficit", raw: num(ens.national_deficit_mwh_yr), text: formatTwh(ens.national_deficit_mwh_yr), unit: "TWh" },
    { id: "reference", raw: num(ens.e_ref_mwh_yr), text: formatTwh(ens.e_ref_mwh_yr), unit: "TWh" },
  ];
  const vars = {
    value: figures[0].text, found: found ?? "--", expected: expected ?? "--",
    neg: isNum(ens.share_negative) && found ? Math.round(ens.share_negative * found) : "--",
    pos: isNum(ens.share_positive) && found ? Math.round(ens.share_positive * found) : "--",
    coverage: figures[3].text, deficit: figures[4].text,
  };
  const s3 = !isNum(ens.national_deficit_mwh_yr) ? "ov_s3_unknown" : ens.national_deficit_mwh_yr > 0 ? "ov_s3_deficit" : "ov_s3_none";
  return {
    selection, evaluable: true, reason: null, cls, figures,
    sentences: [{ key: `ov_s1_${cls}`, vars }, { key: isNum(cov?.share_capacity) ? "ov_s2" : "ov_s2_unknown", vars }, { key: s3, vars }],
  };
}

// -- Fleet and gap --------------------------------------------------------------------------------------------------------------------
export function fleetModel(tables, regionsDoc, selection, scenario) {
  const ens = one(rows(tables, "supply_gap_ensemble"), { technology: selection, scenario });
  const country = one(rows(tables, "supply_gap_country"), { technology: selection, scenario });
  if (!ens || !country || country.status !== "evaluable") {
    return { evaluable: false, reason: country?.reason ?? null, members: [], regions: [], missingOutline: [] };
  }
  const members = rows(tables, "supply_gap_members")
    .filter((r) => r.technology === selection && r.scenario === scenario)
    .map((r) => ({ label: [r.gcm, r.ssp].join(" / "), ssp: r.ssp, gcm: r.gcm, raw: num(r.delta_e_relative), text: formatValue(num(r.delta_e_relative)) }));
  const vals = members.map((m) => m.raw).filter((v) => v !== null).sort((a, b) => a - b);
  const mid = vals.length ? (vals.length % 2 ? vals[(vals.length - 1) / 2] : (vals[vals.length / 2 - 1] + vals[vals.length / 2]) / 2) : null;
  const outlines = new Map((regionsDoc?.regions ?? []).map((r) => [r.region_gid, r]));
  const regions = rows(tables, "supply_gap_regions")
    .filter((r) => r.technology === selection && r.scenario === scenario)
    .map((r) => {
      const o = outlines.get(r.region_gid);
      const rel = isNum(r.delta_e_net_mwh_yr) && isNum(r.e_ref_mwh_yr) && r.e_ref_mwh_yr > 0 ? r.delta_e_net_mwh_yr / r.e_ref_mwh_yr : null;
      return {
        gid: r.region_gid, name: r.region, rings: o?.rings ?? [], drawn: (o?.rings?.length ?? 0) > 0, cls: REGION_CLASSES.includes(r.regional_class) ? r.regional_class : null,
        value: rel, text: formatValue(rel), deficit: num(r.regional_deficit_mwh_yr), deficitText: formatTwh(r.regional_deficit_mwh_yr),
      };
    });
  const national = num(ens.national_deficit_mwh_yr), sum = num(ens.sum_regional_deficits_mwh_yr);
  return {
    evaluable: true, ensemble: { raw: num(ens.delta_e_relative), text: formatValue(num(ens.delta_e_relative)) }, members,
    median: { raw: mid, text: formatValue(mid) }, regions, missingOutline: regions.filter((r) => !r.drawn),
    national: { raw: national, text: formatTwh(national) }, sumRegional: { raw: sum, text: formatTwh(sum) },
    difference: { raw: national !== null && sum !== null ? sum - national : null, text: national !== null && sum !== null ? formatTwh(sum - national) : "--" },
    classed: regions.some((r) => r.cls !== null),
  };
}

// Hydro in its own block: the indicator S of the fleet per member where it is evaluable, the reason where it is not.
export function hydroModel(tables) {
  const comp = one(rows(tables, "fleet_risk_components"), { technology: "hydro" });
  if (!comp) return { state: "absent", reason: null, members: [] };
  if (comp.status !== "evaluable") return { state: "not_evaluable", reason: comp.reason ?? null, members: [], capacity: num(comp.capacity_operating_mw) };
  const members = rows(tables, "fleet_risk_country")
    .filter((r) => r.technology === "hydro")
    .map((r) => ({ label: [r.ghm, r.gcm, r.ssp].join(" / "), ssp: r.ssp, raw: num(r.s_country), text: formatValue(num(r.s_country)) }));
  const vals = members.map((m) => m.raw).filter((v) => v !== null).sort((a, b) => a - b);
  const mid = vals.length ? (vals.length % 2 ? vals[(vals.length - 1) / 2] : (vals[vals.length / 2 - 1] + vals[vals.length / 2]) / 2) : null;
  return { state: "value", reason: null, members, median: { raw: mid, text: formatValue(mid) }, capacity: num(comp.capacity_operating_mw) };
}

export const fill = (tpl, vars) => tpl.replace(/\{(\w+)\}/g, (_, k) => (k in vars ? String(vars[k]) : `{${k}}`));
