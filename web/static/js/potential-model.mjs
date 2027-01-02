// Pure model of the Potential and Climate tabs (V3-12): no DOM. Every number comes from a cell of the potential_<tech> table.
import { rows } from "./fleet-model.mjs";

export const LAND_SCENARIOS = ["restrictive", "central", "permissive"];
export const REFERENCE_MEMBER = "m0";
export const CLIMATE_VARIABLES = ["solar", "wind", "temperature"];
const isNum = (v) => typeof v === "number" && Number.isFinite(v);
const spread = (vals) => (vals.length ? { min: Math.min(...vals), max: Math.max(...vals) } : { min: null, max: null });

// One row per land scenario: eligible area, GW, TWh/yr and energy-weighted CF at m0, and the range of TWh/yr and CF over the members.
export function potentialModel(tables, tech) {
  const all = rows(tables, `potential_${tech}`);
  const byLand = LAND_SCENARIOS.map((land) => {
    const mine = all.filter((r) => r.scenario === land);
    const ref = mine.find((r) => r.member === REFERENCE_MEMBER) ?? null;
    const members = mine.filter((r) => r.member !== REFERENCE_MEMBER);
    const e = spread(members.map((r) => r.E_TWh).filter(isNum));
    const cf = spread(members.map((r) => r.cf_energy_weighted).filter(isNum));
    return {
      land,
      present: Boolean(ref),
      area_km2: ref?.eligible_area_km2 ?? null,
      p_gw: ref?.P_GW ?? null,
      e_twh: ref?.E_TWh ?? null,
      cf: ref?.cf_energy_weighted ?? null,
      n_members: members.length,
      e_min: e.min, e_max: e.max, cf_min: cf.min, cf_max: cf.max,
    };
  });
  return { tech, rows: byLand, available: byLand.some((r) => r.present) };
}

// Scale of the chart: the same axis for the three bars, from zero to the largest value shown.
export function chartScale(model) {
  const tops = model.rows.flatMap((r) => [r.e_max, r.e_twh]).filter(isNum);
  return { lo: 0, hi: tops.length ? Math.max(...tops) : 1 };
}

export const formatTwh = (v) => (isNum(v) ? `${v.toFixed(v >= 100 ? 0 : 1)} TWh/yr` : "--");
export const formatGw = (v) => (isNum(v) ? `${v.toFixed(v >= 100 ? 0 : 1)} GW` : "--");
export const formatKm2 = (v) => (isNum(v) ? `${Math.round(v).toLocaleString("en-US")} km²` : "--");
export const formatCf = (v) => (isNum(v) ? v.toFixed(3) : "--");

// The climate index of the bundle: a figure per variable, with its windows and the sensitivity window.
export function climateModel(figuresDoc) {
  const figs = figuresDoc?.figures ?? [];
  return CLIMATE_VARIABLES.map((v) => figs.find((f) => f.variable === v)).filter(Boolean);
}

// -- interactive climate layers (contract 1.5.0) -------------------------------------------------------------------------------
export const CLIMATE_SSPS = ["ssp126", "ssp370", "ssp585"];
export const SSP_NAMES = { ssp126: "SSP1-2.6", ssp370: "SSP3-7.0", ssp585: "SSP5-8.5" };
export const CLIMATE_SHOWS = ["change", "agree"];
// Radiation and wind change in both directions (a diverging scale centred on zero); temperature only warms (a sequential scale).
export const DIVERGING = { solar: true, wind: true, temperature: false };
export const climateLayerName = (show, variable, ssp) => `${show}_${variable}_${ssp}`;

// The scale of a layer: change is symmetric around zero for the diverging variables, agreement is always from zero to one.
export function climateExtent(name, raw) {
  if (name.startsWith("agree_")) return [0, 1];
  const variable = name.split("_")[1];
  if (!DIVERGING[variable]) return raw;
  const m = Math.max(Math.abs(raw[0]), Math.abs(raw[1])) || 1;
  return [-m, m];
}
