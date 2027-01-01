// State of the country page in the URL (V3-10). An invalid value returns to the default and is reported, never silently kept.
export const TABS = ["overview", "climate", "fleet", "potential", "cost", "expansion", "data"];
export const TECHNOLOGIES = ["solar", "wind", "solar_wind"]; // `solar_wind` is the sum of the two in energy, for the tabs that show it
export const SSPS = ["ssp126", "ssp370", "ssp585"];
export const MODELS = ["ensemble", "gfdl-esm4", "ipsl-cm6a-lr", "mpi-esm1-2-hr", "mri-esm2-0", "ukesm1-0-ll"];
export const LANDS = ["restrictive", "central", "permissive"];
export const FLEETS = ["F0", "F1", "F2", "F3"];
export const DEFAULTS = { tab: "overview", tech: "solar", ssp: "ssp370", model: "ensemble", land: "central", fleet: "F0" };
const ALLOWED = { tab: TABS, tech: TECHNOLOGIES, ssp: SSPS, model: MODELS, land: LANDS, fleet: FLEETS };
const PARAM_KEY = /^p\.[a-z_]+$/;

// `search` is the query string; `technologies` limits `tech` to the technologies the country can evaluate.
// Returns { state, notices }: notices lists the keys whose value was invalid and went back to the default.
export function parseState(search, technologies = TECHNOLOGIES) {
  const q = new URLSearchParams(search);
  const state = { ...DEFAULTS, params: {} };
  if (!technologies.includes(state.tech) && technologies.length) state.tech = technologies[0];
  const notices = [];
  for (const [key, allowed] of Object.entries(ALLOWED)) {
    if (!q.has(key)) continue;
    const v = q.get(key);
    const ok = key === "tech" ? allowed.includes(v) && technologies.includes(v) : allowed.includes(v);
    if (ok) state[key] = v; else notices.push(key);
  }
  for (const [key, raw] of q.entries()) {
    if (!key.startsWith("p.")) continue;
    const v = Number(raw);
    if (PARAM_KEY.test(key) && raw.trim() !== "" && Number.isFinite(v)) state.params[key.slice(2)] = v; else notices.push(key);
  }
  return { state, notices };
}
// Only what differs from the default goes to the URL, in a fixed order, so the same view always has the same link.
export function encodeState(state, technologies = TECHNOLOGIES) {
  const q = new URLSearchParams();
  const base = { ...DEFAULTS };
  if (!technologies.includes(base.tech) && technologies.length) base.tech = technologies[0];
  for (const key of Object.keys(ALLOWED)) if (state[key] !== base[key]) q.set(key, state[key]);
  for (const name of Object.keys(state.params ?? {}).sort()) q.set(`p.${name}`, String(state.params[name]));
  const s = q.toString();
  return s ? `?${s}` : "";
}
