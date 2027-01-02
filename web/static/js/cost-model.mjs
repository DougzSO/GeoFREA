// Pure model of the Cost tab (V3-14): parameters and presets, the fixed colour scale, the difference layer and the national curve.
// No DOM here, so that every rule can be tested against the F6 reference values.
import { ADJUSTABLE, FIXED, DIRECTION, nominalOf, presetOf, lcoeCells, supplyCurve, availableAt } from "./lcoe-kernel.mjs";

export const PRESETS = ["S00", "S15", "S16"];
export const LAYER_LCOE = "lcoe";
export const LAYER_DIFF = "lcoe_diff";
export const SHOWS = [LAYER_LCOE, LAYER_DIFF];

// How each adjustable parameter is shown: digits after the decimal point, whether a fraction is shown as a percentage, one-step size of the keys.
export const PARAM_META = {
  capex_usd_per_kw: { digits: 0, percent: false, step: 10 },
  opex_fixed_frac: { digits: 2, percent: true, step: 0.001 },
  discount_rate: { digits: 1, percent: true, step: 0.005 },
  lifetime_years: { digits: 0, percent: false, step: 1, whole: true },
  degradation_weight: { digits: 2, percent: false, step: 0.05 },
  line_cost_usd_per_km: { digits: 0, percent: false, step: 10000 },
  bay_cost_usd: { digits: 0, percent: false, step: 100000 },
  tortuosity_grid: { digits: 2, percent: false, step: 0.01 },
};

/** Text of a parameter value in the unit the reader sees (a fraction per year is shown as a percentage). */
export function formatParam(name, v) {
  const m = PARAM_META[name];
  if (!m || !Number.isFinite(v)) return "--";
  const shown = m.percent ? v * 100 : v;
  return `${shown.toLocaleString("en-US", { minimumFractionDigits: m.digits, maximumFractionDigits: m.digits })}${m.percent ? "%" : ""}`;
}

const inRange = (r, v) => Number.isFinite(v) && v >= r.minimum && v <= r.maximum;

/**
 * The parameter set of the page: the central case plus the overrides of the address. An override that has no registered range, is outside
 * it, or is not a whole lifetime is refused and reported; it is never used (D6).
 */
export function parametersFrom(registered, fixed, overrides = {}) {
  const p = nominalOf(registered, fixed), reg = new Map(registered.map((r) => [r.name, r])), rejected = [];
  for (const [name, v] of Object.entries(overrides)) {
    const r = reg.get(name);
    if (!r || !ADJUSTABLE.includes(name) || !inRange(r, v) || (PARAM_META[name]?.whole && !Number.isInteger(v))) rejected.push(name);
    else p[name] = v;
  }
  return { p, rejected };
}

/** What differs from the central case, to go to the address. */
export function overridesOf(p, registered, fixed) {
  const nominal = nominalOf(registered, fixed), out = {};
  for (const k of ADJUSTABLE) if (p[k] !== nominal[k]) out[k] = p[k];
  return out;
}

/** "S00", "S15" or "S16" when the set equals that preset; "custom" otherwise. */
export function presetName(p, registered, fixed) {
  for (const id of PRESETS) {
    const q = presetOf(registered, fixed, id);
    if (ADJUSTABLE.every((k) => q[k] === p[k])) return id;
  }
  return "custom";
}

/** True when the set is not the central case: the national curve is then exploratory and labelled so (D8). */
export const isExploratory = (p, registered, fixed) => presetName(p, registered, fixed) !== "S00";

function quantile(values, q) {
  const v = Float64Array.from(values.filter(Number.isFinite)).sort();
  return v.length ? v[Math.min(v.length - 1, Math.floor(q * v.length))] : null;
}

/**
 * The colour scale is fixed once for the country and technology, from the cells under the favourable and the adverse limits, so that a change
 * of a parameter moves the colours and not the scale. The top is the 98th percentile of the adverse case (a few cells with almost no
 * energy would otherwise flatten the map); the value under the cursor is never clipped. The difference scale is symmetric around zero.
 */
export function colourScales(cells, registered, fixed) {
  const favourable = lcoeCells(cells.cf, cells.dist, cells.low, cells.high, presetOf(registered, fixed, "S15"));
  const adverse = lcoeCells(cells.cf, cells.dist, cells.low, cells.high, presetOf(registered, fixed, "S16"));
  const central = lcoeCells(cells.cf, cells.dist, cells.low, cells.high, presetOf(registered, fixed, "S00"));
  const lo = quantile(favourable, 0.0), hi = quantile(adverse, 0.98);
  const diffs = [favourable, adverse].map((a) => a.map((v, i) => v - central[i]));
  const m = Math.max(...diffs.map((d) => quantile(d.map(Math.abs), 0.98) ?? 0));
  return { lcoe: lo === null || hi === null ? null : [lo, hi], diff: m > 0 ? [-m, m] : null, central };
}

/** The difference of a layer from the central one, in the same unit; a cell with no finite value in either stays without value. */
export function differenceLayer(current, central) {
  const out = new Float32Array(current.length);
  for (let i = 0; i < out.length; i++) out[i] = current[i] - central[i]; // Infinity - Infinity is NaN: no value
  return out;
}

/** The scale of the national curve: fixed from the adverse case, up to the cost that holds 98% of its energy. */
export function curveScale(adverseCurve, favourableCurve) {
  const top = (c) => {
    if (!c.lcoe.length) return 0;
    const target = 0.98 * c.total.twh;
    let i = 0;
    while (i < c.cumTwh.length - 1 && c.cumTwh[i] < target) i++;
    return c.lcoe[i];
  };
  return { xMax: Math.max(top(adverseCurve), top(favourableCurve)), yMax: Math.max(adverseCurve.total.twh, favourableCurve.total.twh) };
}

/** Points of the step curve at `n` costs between 0 and xMax: the energy (TWh/yr) available at or below each cost. */
export function curvePoints(curve, xMax, n = 120) {
  const pts = [];
  for (let i = 0; i <= n; i++) { const x = (xMax * i) / n; pts.push([x, availableAt(curve, x).twh]); }
  return pts;
}

/** The answer to "how much is available at a cost": the energy and the capacity, or null when the input is not a cost. */
export function readAtCost(curve, text) {
  if (typeof text !== "string" || text.trim() === "") return null;
  const v = Number(text);
  return Number.isFinite(v) && v >= 0 ? { cost: v, ...availableAt(curve, v) } : null;
}

export { FIXED, DIRECTION, supplyCurve, lcoeCells, presetOf, nominalOf };
