// LCOE kernel of the Cost tab (V3-13): the reduced form of plan section 4, in double precision, as pure functions.
//
//   LCOE = opex_var + [1000 capex (1 + opex_fixed A_o) + bay / P_ref + D_sub line tau / P_ref] / (8760 CF A_e(d)),   d = low + w (high - low)
//
// It repeats `geofrea_platform.reduced` (checked against `lcoe_block` of F6 by the reference vectors in tests/fixtures). No DOM, no I/O.

export const HOURS = 8760;

/** Registered (adjustable) parameters of a country: the keys of the scenario table of F6. */
export const ADJUSTABLE = ["capex_usd_per_kw", "opex_fixed_frac", "discount_rate", "lifetime_years", "degradation_weight", "line_cost_usd_per_km", "bay_cost_usd", "tortuosity_grid"];
/** The parameters that the central case holds fixed (no registered range). */
export const FIXED = ["opex_var_usd_per_mwh", "reference_project_mw"];
/** +1: the LCOE rises with the parameter; -1: it falls (`SCENARIO_PARAMETERS` of F6). */
export const DIRECTION = { capex_usd_per_kw: 1, opex_fixed_frac: 1, discount_rate: 1, lifetime_years: -1, degradation_weight: 1, line_cost_usd_per_km: 1, bay_cost_usd: 1, tortuosity_grid: 1 };

export class KernelInputError extends Error {}

/** sum_{t=1..n} (1 + r)^-t ; the limit at zero rate is n. */
export function annuity(rate, years) {
  if (rate === 0) return years;
  return -Math.expm1(-years * Math.log1p(rate)) / rate;
}

/** sum_{t=1..n} (1 - d)^(t-1) (1 + r)^-t, with expm1 and log1p as in the kernel of F6. */
export function energyAnnuity(rate, degradation, years) {
  const logQ = Math.log1p(-degradation) - Math.log1p(rate);
  const geometric = logQ === 0 ? years : Math.expm1(years * logQ) / Math.expm1(logQ);
  return geometric / (1 + rate);
}

/** Numerator pieces that do not depend on the cell. */
function shared(p) {
  const aO = annuity(p.discount_rate, p.lifetime_years);
  const ref = p.reference_project_mw;
  return {
    ref,
    capital: 1000 * p.capex_usd_per_kw * (1 + p.opex_fixed_frac * aO) + p.bay_cost_usd / ref,
    perKm: (p.line_cost_usd_per_km * p.tortuosity_grid) / ref,
  };
}

/** LCOE of one cell in USD/MWh; Infinity where the capacity factor is not positive (zero energy). */
export function lcoeReduced(cf, distSubKm, degradationLow, degradationHigh, p) {
  const s = shared(p);
  return lcoeWith(s, cf, distSubKm, degradationLow, degradationHigh, p);
}
function lcoeWith(s, cf, dist, low, high, p) {
  if (!(cf > 0)) return Infinity;
  const d = low + p.degradation_weight * (high - low);
  const aE = energyAnnuity(p.discount_rate, d, p.lifetime_years);
  return p.opex_var_usd_per_mwh + (s.capital + dist * s.perKm) / (HOURS * cf * aE);
}

/** LCOE of every cell (arrays of equal length); the loop is the hot path of the Cost tab. */
export function lcoeCells(cf, dist, low, high, p) {
  const n = cf.length, out = new Float64Array(n), s = shared(p);
  for (let i = 0; i < n; i++) out[i] = lcoeWith(s, cf[i], dist[i], low[i], high[i], p);
  return out;
}

/**
 * Supply curve from the bins of one land scenario and member: bins sorted by LCOE, with the cumulative capacity (GW) and energy (TWh).
 * `bins` is the `supply_bins_<ISO>_<tech>.json` document; the energy of a bin is capacity * 8760 * CF at the reference climate of the bin.
 */
export function supplyCurve(bins, p, land = "central", member = "m0") {
  const col = Object.fromEntries(bins.columns.map((c, i) => [c, i]));
  const rows = bins.rows.filter((r) => r[col.land_scenario] === land && r[col.member] === member);
  const s = shared(p);
  const items = rows.map((r) => {
    const cf = r[col.cf], mw = r[col.capacity_mw];
    return { lcoe: lcoeWith(s, cf, r[col.dist_sub_km], r[col.degradation_low], r[col.degradation_high], p), mw, mwh: mw * HOURS * cf };
  });
  items.sort((a, b) => (a.lcoe === b.lcoe ? 0 : a.lcoe < b.lcoe ? -1 : 1));
  const lcoe = new Float64Array(items.length), cumGw = new Float64Array(items.length), cumTwh = new Float64Array(items.length);
  let gw = 0, twh = 0;
  items.forEach((it, i) => { gw += it.mw / 1000; twh += it.mwh / 1e6; lcoe[i] = it.lcoe; cumGw[i] = gw; cumTwh[i] = twh; });
  return { lcoe, cumGw, cumTwh, total: { gw, twh } };
}

/** Cumulative energy and capacity of the bins whose LCOE is at most `threshold` (USD/MWh). */
export function availableAt(curve, threshold) {
  let lo = 0, hi = curve.lcoe.length; // first index with lcoe > threshold
  while (lo < hi) { const mid = (lo + hi) >> 1; if (curve.lcoe[mid] <= threshold) lo = mid + 1; else hi = mid; }
  return lo === 0 ? { gw: 0, twh: 0 } : { gw: curve.cumGw[lo - 1], twh: curve.cumTwh[lo - 1] };
}

// -- registered values (D6) --------------------------------------------------------------------------------------------------

const byName = (registered) => new Map(registered.map((r) => [r.name, r]));

/** The central case: the registered nominal value of each adjustable parameter, plus the fixed parameters. */
export function nominalOf(registered, fixed) {
  const reg = byName(registered), p = { ...fixed };
  for (const k of ADJUSTABLE) if (reg.has(k)) p[k] = reg.get(k).nominal;
  return p;
}

/** A preset: S00 (central), S15 (every parameter at its favorable limit) or S16 (every parameter at its adverse limit). */
export function presetOf(registered, fixed, id) {
  if (id === "S00") return nominalOf(registered, fixed);
  if (id !== "S15" && id !== "S16") throw new KernelInputError(`unknown preset ${id}`);
  const reg = byName(registered), p = nominalOf(registered, fixed);
  for (const k of ADJUSTABLE) {
    if (!reg.has(k)) continue;
    const { minimum, maximum } = reg.get(k);
    const favourable = DIRECTION[k] > 0 ? minimum : maximum, adverse = DIRECTION[k] > 0 ? maximum : minimum;
    p[k] = id === "S15" ? favourable : adverse;
  }
  return p;
}

/**
 * Refuses what the kernel must never compute: a missing or non-finite value, a lifetime that is not a whole number of years, a value
 * outside the registered range of the country, and a change of a parameter that has no registered range there.
 * `registered` is the list of `parameters.json` entries of the country and technology ({name, nominal, minimum, maximum}).
 */
export function checkParameters(p, registered) {
  const reg = byName(registered);
  for (const k of [...ADJUSTABLE, ...FIXED]) {
    if (typeof p[k] !== "number" || !Number.isFinite(p[k])) throw new KernelInputError(`${k}: not a finite number`);
  }
  if (!Number.isInteger(p.lifetime_years) || p.lifetime_years < 1) throw new KernelInputError("lifetime_years: must be a whole number of years");
  if (p.reference_project_mw <= 0) throw new KernelInputError("reference_project_mw: must be positive");
  if (p.opex_var_usd_per_mwh < 0) throw new KernelInputError("opex_var_usd_per_mwh: must not be negative");
  if (p.discount_rate <= -1) throw new KernelInputError("discount_rate: must be above -1");
  for (const k of ADJUSTABLE) {
    const r = reg.get(k);
    if (!r) throw new KernelInputError(`${k}: no registered range in this country`);
    if (p[k] < r.minimum || p[k] > r.maximum) throw new KernelInputError(`${k}: ${p[k]} is outside the registered range [${r.minimum}, ${r.maximum}]`);
  }
  return p;
}

/** Checked LCOE of the cells: the entry point the interface uses. */
export function lcoeChecked(cells, p, registered) {
  checkParameters(p, registered);
  for (const k of ["cf", "dist", "low", "high"]) {
    const a = cells[k];
    if (!a || a.length !== cells.cf.length) throw new KernelInputError(`cells.${k}: missing or of another length`);
  }
  return lcoeCells(cells.cf, cells.dist, cells.low, cells.high, p);
}
