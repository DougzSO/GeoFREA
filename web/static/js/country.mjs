// Controller of the country page (V3-10): header, seven tabs, state in the URL, data loaded when a tab opens, designed states.
import { TABS, parseState, encodeState } from "./country-state.mjs";
import { parseIndex, parseLayer } from "./cellmap-model.mjs";
import { formatValue, formatShare } from "./worldmap-model.mjs";
import { potentialModel, chartScale, climateModel, climateExtent, climateLayerName, CLIMATE_SSPS, CLIMATE_SHOWS, SSP_NAMES, DIVERGING, LAND_SCENARIOS, CLIMATE_VARIABLES, formatTwh as potTwh, formatGw, formatKm2, formatCf } from "./potential-model.mjs";
import { PARAM_META, PRESETS, LAYER_LCOE, LAYER_DIFF, SHOWS, formatParam, parametersFrom, overridesOf, presetName, isExploratory, colourScales, differenceLayer, curveScale, curvePoints, readAtCost, supplyCurve, lcoeCells, presetOf, nominalOf } from "./cost-model.mjs";
import { ADJUSTABLE } from "./lcoe-kernel.mjs";
import { overviewModel, fleetModel, hydroModel, fill as fillTpl, REGION_CLASS_TOKEN, SELECTIONS, SCENARIOS } from "./fleet-model.mjs";

const data = JSON.parse(document.getElementById("data-country").textContent);
const S = data.strings;
const root = document.getElementById("country-app");
const techs = data.technologies.length ? data.technologies : ["solar", "wind"];
const stateTechs = [...techs, "solar_wind"];
const el = (tag, attrs = {}, text) => {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, v);
  if (text !== undefined) e.textContent = text;
  return e;
};
const fill = (tpl, vars) => tpl.replace(/\{(\w+)\}/g, (_, k) => (k in vars ? vars[k] : `{${k}}`));

let { state, notices } = parseState(location.search, stateTechs);
let climateVariable = CLIMATE_VARIABLES[0];
let current = null; // the map of the open tab
const loaded = new Map(); // tab -> promise of its data (each tab loads once, when opened)

function sync(push) {
  const url = location.pathname + encodeState(state, stateTechs) + location.hash;
  (push ? history.pushState : history.replaceState).call(history, null, "", url);
}

// -- designed states -----------------------------------------------------------------------------------------------------------
const stateBox = (kind, text, retry) => {
  const box = el("div", { class: `state-box state-${kind}`, role: kind === "error" ? "alert" : "status" });
  box.append(el("p", {}, text));
  if (retry) { const b = el("button", { type: "button" }, S.retry); b.addEventListener("click", retry); box.append(b); }
  return box;
};

async function fetchBuffer(name) {
  const r = await fetch(`${data.bundle_base}${name}`);
  if (!r.ok) throw new Error(`${name}: ${r.status}`);
  return r.arrayBuffer();
}
async function loadLayers(tech) {
  const key = `layers:${tech}`;
  if (!loaded.has(key)) {
    loaded.set(key, (async () => {
      const doc = JSON.parse(new TextDecoder().decode(await fetchBuffer(`cell_layers_${data.iso3}_${tech}.json`)));
      const index = parseIndex(await fetchBuffer(doc.index_file));
      const layers = {};
      await Promise.all(doc.layers.map(async (l) => { layers[l.name] = parseLayer(await fetchBuffer(l.file)); }));
      return { doc, index, layers };
    })().catch((e) => { loaded.delete(key); throw e; }));
  }
  return loaded.get(key);
}

async function loadTables() {
  if (!loaded.has("tables")) {
    loaded.set("tables", (async () => {
      const tables = JSON.parse(new TextDecoder().decode(await fetchBuffer(`country_tables_${data.iso3}.json`)));
      let regions = null;
      try { regions = JSON.parse(new TextDecoder().decode(await fetchBuffer(`regions_${data.iso3}.json`))); } catch { regions = null; }
      return { tables, regions };
    })().catch((e) => { loaded.delete("tables"); throw e; }));
  }
  return loaded.get("tables");
}

// A strip of dots: one row per SSP, one dot per member, the median marked, the zero line dashed. Values are relative changes.
function stripChart(members, median, label) {
  const NS = "http://www.w3.org/2000/svg", rowsOf = ["ssp126", "ssp370", "ssp585"];
  const vals = members.map((m) => m.raw).filter((v) => v !== null);
  if (!vals.length) return stateBox("not-evaluable", S.not_evaluable_tab);
  let lo = Math.min(0, ...vals), hi = Math.max(0, ...vals);
  if (lo === hi) { lo -= 0.01; hi += 0.01; }
  const W = 640, H = 150, L = 64, R = 16, x = (v) => L + ((v - lo) / (hi - lo)) * (W - L - R);
  const svg = document.createElementNS(NS, "svg");
  svg.setAttribute("viewBox", `0 0 ${W} ${H}`); svg.setAttribute("class", "strip"); svg.setAttribute("role", "img"); svg.setAttribute("aria-label", label);
  const add = (tag, attrs, text) => { const n = document.createElementNS(NS, tag); for (const [k, v] of Object.entries(attrs)) n.setAttribute(k, v); if (text !== undefined) n.textContent = text; svg.append(n); return n; };
  add("line", { x1: x(0), x2: x(0), y1: 8, y2: H - 28, class: "strip-zero" });
  rowsOf.forEach((ssp, i) => {
    const y = 26 + i * 36;
    add("text", { x: 4, y: y + 4, class: "strip-label" }, ssp.toUpperCase());
    add("line", { x1: L, x2: W - R, y1: y, y2: y, class: "strip-axis" });
    for (const m of members.filter((q) => q.ssp === ssp && q.raw !== null)) add("circle", { cx: x(m.raw), cy: y, r: 5, class: "strip-dot" }).append(Object.assign(document.createElementNS(NS, "title"), { textContent: `${m.label}: ${m.text}` }));
  });
  if (median.raw !== null) {
    add("line", { x1: x(median.raw), x2: x(median.raw), y1: 8, y2: H - 28, class: "strip-median" });
    add("text", { x: x(median.raw), y: H - 6, "text-anchor": "middle", class: "strip-median-label" }, `${S.median}: ${median.text}`);
  }
  add("text", { x: L, y: H - 6, class: "strip-label" }, formatValue(lo)); add("text", { x: W - R, y: H - 6, "text-anchor": "end", class: "strip-label" }, formatValue(hi));
  return svg;
}
const reasonText = (code) => (code ? (S[`reason_${code}`] ?? fillTpl(S.reason_unknown, { code })) : "--");
const note = (text) => el("p", { class: "note" }, text);

// -- panels ---------------------------------------------------------------------------------------------------------------------
function attribution() {
  const p = el("p", { class: "map-attribution" });
  p.append(el("strong", {}, `${S.attribution}: `), document.createTextNode(data.attribution.join("; ")));
  return p;
}
function controls(items) {
  const form = el("div", { class: "controls" });
  for (const { key, label, options, names } of items) {
    const id = `ctl-${key}`, wrap = el("label", { for: id }, label), sel = el("select", { id });
    for (const o of options) { const opt = el("option", { value: o }, names?.[o] ?? o); if (state[key] === o) opt.selected = true; sel.append(opt); }
    sel.addEventListener("change", () => { state = { ...state, [key]: sel.value }; sync(true); render(); });
    form.append(wrap, sel);
  }
  return form;
}

async function overviewPanel(panel) {
  const holder = el("div", { class: "overview" });
  panel.append(holder);
  holder.append(stateBox("loading", S.loading));
  const draw = async () => {
    holder.replaceChildren(stateBox("loading", S.loading));
    let loadedTables;
    try { loadedTables = await loadTables(); } catch { holder.replaceChildren(stateBox("error", S.load_error, draw)); return; }
    holder.replaceChildren();
    const sels = ["solar_wind", ...techs];
    holder.append(controls([{ key: "tech", label: S.ctl_selection, options: sels, names: Object.fromEntries(sels.map((t) => [t, S[`sel_${t}`]])) }]));
    const m = overviewModel(loadedTables.tables, sels.includes(state.tech) ? state.tech : "solar_wind");
    if (!m.evaluable) { holder.append(stateBox("not-evaluable", S.not_evaluable_tab), note(S.ov_caveat_fixed)); return; }
    const fig = el("dl", { class: "key-figures" });
    for (const f of m.figures) { const box = el("div", { class: "figure" }); box.append(el("dt", {}, S[`fig_${f.id}`]), el("dd", { "data-figure": f.id, "data-raw": f.raw === null ? "" : String(f.raw) }, f.text)); fig.append(box); }
    const sentences = el("ul", { class: "sentences" });
    for (const sent of m.sentences) sentences.append(el("li", { "data-sentence": sent.key }, fillTpl(S[sent.key], sent.vars)));
    const caveats = el("ul", { class: "caveats" });
    for (const k of ["ov_caveat_fixed", "ov_caveat_coverage", "ov_caveat_agreement"]) caveats.append(el("li", {}, S[k]));
    holder.append(fig, sentences, el("h3", {}, S.caveats_title), caveats);
    // every selection in one table, as before
    const rowsSel = ["solar_wind", "solar", "wind"].map((sel) => [sel, data.metric?.[sel]]).filter(([, r]) => r);
    if (rowsSel.length) {
      const table = el("table", { class: "figures" });
      table.append(el("caption", {}, S.overview_caption));
      const head = el("tr"); for (const h of [S.col_selection, S.col_value, S.col_members, S.col_coverage]) head.append(el("th", { scope: "col" }, h));
      table.append(head);
      for (const [sel, r] of rowsSel) {
        const tr = el("tr");
        tr.append(el("th", { scope: "row" }, S[`sel_${sel}`]));
        if (r.status !== "value") for (let i = 0; i < 3; i++) tr.append(el("td", { title: S.not_evaluable_tab }, "--"));
        else tr.append(el("td", {}, formatValue(r.value)), el("td", {}, `${r.n_members_found}/${r.n_members_expected}`), el("td", {}, formatShare(r.coverage_share)));
        table.append(tr);
      }
      holder.append(table);
    }
  };
  await draw();
}

async function fleetPanel(panel) {
  const holder = el("div", { class: "fleet" });
  panel.append(holder);
  const draw = async () => {
    holder.replaceChildren(stateBox("loading", S.loading));
    let t;
    try { t = await loadTables(); } catch { holder.replaceChildren(stateBox("error", S.load_error, draw)); return; }
    holder.replaceChildren();
    const sels = ["solar_wind", ...techs];
    holder.append(controls([
      { key: "tech", label: S.ctl_selection, options: sels, names: Object.fromEntries(sels.map((x) => [x, S[`sel_${x}`]])) },
      { key: "fleet", label: S.ctl_fleet, options: SCENARIOS, names: Object.fromEntries(SCENARIOS.map((x) => [x, `${x}: ${S[`fleet_${x}`]}`])) },
    ]));
    const selection = sels.includes(state.tech) ? state.tech : "solar_wind";
    const fm = fleetModel(t.tables, t.regions, selection, state.fleet);
    if (!fm.evaluable) holder.append(stateBox("not-evaluable", fm.reason ? reasonText(fm.reason) : S.not_evaluable_tab));
    else {
      holder.append(el("h3", {}, S.fleet_regions_title));
      if (selection === "solar_wind") holder.append(note(S.fleet_no_class_sum));
      const mapRoot = el("div", { class: "map-root" });
      holder.append(mapRoot);
      const { RegionMap } = await import("./cellmap.mjs");
      const classNames = { favourable: S.class_favourable, adverse: S.class_adverse, indeterminate: S.class_indeterminate, none: S.class_none };
      current = new RegionMap(mapRoot, { strings: S, rings: data.rings, mode: "class", classNames, classTokens: REGION_CLASS_TOKEN }, fm.regions);
      if (fm.missingOutline.length) holder.append(note(fillTpl(S.fleet_no_outline, { names: fm.missingOutline.map((r) => r.name).join(", ") })));
      holder.append(note(S.fleet_indeterminate));
      holder.append(el("h3", {}, S.fleet_members_title), stripChart(fm.members, fm.median, S.fleet_members_title));
      const dl = el("dl", { class: "key-figures compact" });
      for (const [id, text, raw] of [["ensemble", fm.ensemble.text, fm.ensemble.raw], ["median", fm.median.text, fm.median.raw]]) {
        const box = el("div", { class: "figure" }); box.append(el("dt", {}, S[`fig_${id}`]), el("dd", { "data-figure": id, "data-raw": raw === null ? "" : String(raw) }, text)); dl.append(box);
      }
      holder.append(dl);
      holder.append(el("h3", {}, S.fleet_deficit_title));
      const dd = el("dl", { class: "key-figures compact" });
      for (const [id, v] of [["national", fm.national], ["sum_regional", fm.sumRegional], ["difference", fm.difference]]) {
        const box = el("div", { class: "figure" }); box.append(el("dt", {}, S[`fig_${id}`]), el("dd", { "data-figure": id, "data-raw": v.raw === null ? "" : String(v.raw) }, v.text)); dd.append(box);
      }
      holder.append(dd, note(S.fleet_deficit_explain));
      const det = el("details", {}); det.append(el("summary", {}, S.fleet_table_title));
      const table = el("table", { class: "figures" });
      const head = el("tr"); for (const h of [S.col_region, S.col_class, S.col_value, S.col_deficit]) head.append(el("th", { scope: "col" }, h));
      table.append(head);
      for (const r of fm.regions) {
        const tr = el("tr", { "data-region": r.gid });
        tr.append(el("th", { scope: "row" }, r.drawn ? r.name : `${r.name} (${S.no_outline})`), el("td", {}, r.cls ? S[`class_${r.cls}`] : S.class_none), el("td", {}, r.text), el("td", {}, r.deficitText));
        table.append(tr);
      }
      det.append(table); holder.append(det);
    }
    holder.append(el("h3", {}, S.hydro_title));
    const h = hydroModel(t.tables);
    if (h.state === "absent") holder.append(stateBox("not-evaluable", S.hydro_absent));
    else if (h.state === "not_evaluable") holder.append(stateBox("not-evaluable", fillTpl(S.hydro_not_evaluable, { reason: reasonText(h.reason) })));
    else {
      holder.append(note(S.hydro_explain), stripChart(h.members, h.median, S.hydro_title));
      const box = el("p", {}); box.append(el("strong", {}, `${S.median}: `), el("span", { "data-figure": "hydro_median", "data-raw": h.median.raw === null ? "" : String(h.median.raw) }, h.median.text)); holder.append(box);
    }
    holder.append(el("h3", {}, S.caveats_title));
    const caveats = el("ul", { class: "caveats" });
    for (const k of ["ov_caveat_fixed", "fleet_indeterminate", "fleet_announced"]) caveats.append(el("li", {}, S[k]));
    holder.append(caveats);
  };
  await draw();
}

async function potentialPanel(panel) {
  if (!techs.includes(state.tech)) { state = { ...state, tech: techs[0] }; sync(false); }
  panel.append(controls([
    { key: "tech", label: S.ctl_tech, options: techs, names: Object.fromEntries(techs.map((t) => [t, S[`tech_${t}`]])) },
    { key: "land", label: S.ctl_land, options: LAND_SCENARIOS, names: Object.fromEntries(LAND_SCENARIOS.map((l) => [l, S[`land_${l}`]])) },
  ]));
  const summary = el("div", { class: "potential-summary" });
  panel.append(summary);
  potentialSummary(summary);
  panel.append(note(S.pot_map_central));
  const holder = el("div", { class: "map-holder" });
  panel.append(holder);
  const loading = stateBox("loading", S.loading);
  holder.append(loading);
  const draw = async () => {
    holder.replaceChildren(loading);
    try {
      const { doc, index, layers } = await loadLayers(state.tech);
      const { CellMap } = await import("./cellmap.mjs");
      holder.replaceChildren();
      const picker = el("label", { for: "ctl-layer" }, S.ctl_layer), sel = el("select", { id: "ctl-layer" });
      for (const l of doc.layers) sel.append(el("option", { value: l.name }, S[`layer_${l.name}`] ?? l.name));
      sel.value = "cf_median" in layers ? "cf_median" : doc.layers[0].name;
      const mapRoot = el("div", { class: "map-root" });
      holder.append(picker, sel, mapRoot);
      current = new CellMap(mapRoot, { strings: S, rings: data.rings, layer: sel.value }, doc, index, layers);
      sel.addEventListener("change", () => current.setLayer(sel.value));
      holder.append(attribution());
    } catch (e) {
      console.error(e);
      holder.replaceChildren(stateBox("error", S.load_error, draw));
    }
  };
  await draw();
}

// Table and bar chart of the technical potential by land scenario; the marker is the reference climate, the bar the range over members.
async function potentialSummary(box) {
  box.append(stateBox("loading", S.loading));
  try {
    const { tables } = await loadTables();
    const model = potentialModel(tables, state.tech);
    box.replaceChildren();
    if (!model.available) { box.append(stateBox("not-evaluable", S.pot_unavailable)); return; }
    box.append(note(S.pot_gross), note(S.pot_land_limits), potentialChart(model), potentialTable(model));
  } catch (e) {
    box.replaceChildren(stateBox("error", S.load_error, () => { box.replaceChildren(); potentialSummary(box); }));
  }
}
function potentialTable(model) {
  const t = el("table", { class: "potential-table" });
  t.append(el("caption", {}, S.pot_caption));
  const head = el("tr");
  for (const c of ["col_land", "col_area", "col_power", "col_energy", "col_cf", "col_range"]) head.append(Object.assign(el("th", { scope: "col" }, S[c])));
  const thead = el("thead");
  thead.append(head);
  t.append(thead);
  const body = el("tbody");
  for (const r of model.rows) {
    const tr = el("tr", { "data-land": r.land, class: r.land === state.land ? "is-selected" : "" });
    tr.append(el("th", { scope: "row" }, S[`land_${r.land}`]), el("td", {}, formatKm2(r.area_km2)), el("td", {}, formatGw(r.p_gw)), el("td", {}, potTwh(r.e_twh)), el("td", {}, formatCf(r.cf)), el("td", {}, `${potTwh(r.e_min)} – ${potTwh(r.e_max)}`));
    body.append(tr);
  }
  t.append(body);
  return t;
}
function potentialChart(model) {
  const NS = "http://www.w3.org/2000/svg", W = 640, H = 150, L = 96, R = 16, { hi } = chartScale(model);
  const x = (v) => L + (v / hi) * (W - L - R);
  const svg = document.createElementNS(NS, "svg");
  svg.setAttribute("viewBox", `0 0 ${W} ${H}`); svg.setAttribute("class", "potential-chart"); svg.setAttribute("role", "img");
  svg.setAttribute("aria-label", fill(S.pot_chart_label, { tech: S[`tech_${model.tech}`] }));
  const add = (tag, attrs, text) => { const n = document.createElementNS(NS, tag); for (const [k, v] of Object.entries(attrs)) n.setAttribute(k, v); if (text !== undefined) n.textContent = text; svg.append(n); return n; };
  model.rows.forEach((r, i) => {
    const y = 20 + i * 36, on = r.land === state.land;
    add("text", { x: 4, y: y + 4, class: "strip-label" }, S[`land_${r.land}`]);
    if (r.e_min === null) return;
    add("rect", { x: x(r.e_min), y: y - 8, width: Math.max(2, x(r.e_max) - x(r.e_min)), height: 16, class: on ? "pot-bar is-selected" : "pot-bar" });
    add("line", { x1: x(r.e_twh), x2: x(r.e_twh), y1: y - 12, y2: y + 12, class: "pot-marker" }).append(Object.assign(document.createElementNS(NS, "title"), { textContent: `${S.pot_marker}: ${potTwh(r.e_twh)}` }));
  });
  add("text", { x: L, y: H - 6, class: "strip-label" }, potTwh(0)); add("text", { x: W - R, y: H - 6, "text-anchor": "end", class: "strip-label" }, potTwh(hi));
  add("text", { x: W / 2, y: H - 6, "text-anchor": "middle", class: "strip-label" }, `| ${S.pot_marker}`);
  return svg;
}

async function loadClimateLayers() {
  if (!loaded.has("climate-layers")) {
    loaded.set("climate-layers", (async () => {
      const doc = JSON.parse(new TextDecoder().decode(await fetchBuffer(`climate_layers_${data.iso3}.json`)));
      const index = parseIndex(await fetchBuffer(doc.index_file));
      const layers = {};
      await Promise.all(doc.layers.map(async (l) => { layers[l.name] = parseLayer(await fetchBuffer(l.file)); }));
      return { doc, index, layers };
    })().catch((e) => { loaded.delete("climate-layers"); throw e; }));
  }
  return loaded.get("climate-layers");
}

let climateSsp = "ssp370", climateShow = "change";
// Interactive map of the ensemble-mean change (or of the agreement between models) of one variable, in the grid of the forcing.
async function climateMap(box, variable, form) {
  box.append(stateBox("loading", S.loading));
  try {
    const { doc, index, layers } = await loadClimateLayers();
    const { CellMap } = await import("./cellmap.mjs");
    box.replaceChildren();
    const pick = (id, label, options, names, current, set) => {
      const sel = el("select", { id });
      for (const o of options) { const opt = el("option", { value: o }, names[o]); if (o === current) opt.selected = true; sel.append(opt); }
      sel.addEventListener("change", () => { set(sel.value); map.setLayer(climateLayerName(climateShow, variable, climateSsp)); });
      form.append(el("label", { for: id }, label), sel);
    };
    const root = el("div", { class: "map-root" });
    box.append(root);
    const css = (name, fallback) => getComputedStyle(document.documentElement).getPropertyValue(name).trim() || fallback;
    const ramp = DIVERGING[variable] ? [css("--class-loss-all", "#b2182b"), css("--class-mixed", "#eeeeee"), css("--class-gain-all", "#2166ac")] : undefined;
    const labelOf = (name) => `${S[`show_${name.split("_")[0]}`]}: ${S[`var_${variable}`]}, ${SSP_NAMES[name.split("_")[2]]}`;
    if (current) current.destroy();
    const map = new CellMap(root, { strings: S, rings: data.rings, layer: climateLayerName(climateShow, variable, climateSsp), ramp, extentOf: climateExtent, labelOf }, doc, index, layers);
    current = map;
    const names = Object.fromEntries(CLIMATE_SSPS.map((k) => [k, SSP_NAMES[k]]));
    pick("ctl-ssp", S.ctl_ssp, CLIMATE_SSPS, names, climateSsp, (v) => { climateSsp = v; });
    pick("ctl-show", S.ctl_show, CLIMATE_SHOWS, Object.fromEntries(CLIMATE_SHOWS.map((k) => [k, S[`show_${k}`]])), climateShow, (v) => { climateShow = v; });
    box.append(note(S.clim_map_window));
  } catch (e) {
    console.error(e);
    box.replaceChildren(stateBox("error", S.load_error, () => { box.replaceChildren(); climateMap(box, variable, form); }));
  }
}

async function climatePanel(panel) {
  panel.append(el("h2", {}, S.clim_title));
  const holder = el("div", { class: "climate" });
  panel.append(holder);
  const draw = async () => {
    holder.replaceChildren(stateBox("loading", S.loading));
    try {
      const doc = JSON.parse(new TextDecoder().decode(await fetchBuffer(`climate_figures_${data.iso3}.json`)));
      const figs = climateModel(doc);
      if (!figs.length) { holder.replaceChildren(stateBox("not-evaluable", S.clim_unavailable)); return; }
      if (!figs.some((f) => f.variable === climateVariable)) climateVariable = figs[0].variable;
      const fig = figs.find((f) => f.variable === climateVariable);
      holder.replaceChildren();
      const form = el("div", { class: "controls" }), sel = el("select", { id: "ctl-variable" });
      for (const f of figs) { const o = el("option", { value: f.variable }, S[`var_${f.variable}`]); if (f.variable === climateVariable) o.selected = true; sel.append(o); }
      sel.addEventListener("change", () => { climateVariable = sel.value; draw(); });
      form.append(el("label", { for: "ctl-variable" }, S.ctl_variable), sel);
      const img = el("img", { class: "climate-figure", src: `${data.bundle_base}${fig.file}`, width: String(fig.width_px), height: String(fig.height_px), alt: fill(S.clim_alt, { variable: S[`var_${fig.variable}`], country: data.country }), loading: "lazy" });
      const mapBox = el("div", { class: "map-holder" });
      holder.append(form, note(S.clim_map_note), mapBox);
      await climateMap(mapBox, fig.variable, form);
      holder.append(el("h3", {}, S.clim_static_title), note(S.clim_explain), img, note(S.clim_sensitivity), attribution());
    } catch (e) {
      console.error(e);
      holder.replaceChildren(stateBox("error", S.load_error, draw));
    }
  };
  await draw();
}

// -- Cost tab (V3-14): the LCOE of every cell and the national supply curve, recomputed in the browser from the registered parameters --
async function loadParameters() {
  if (!loaded.has("parameters")) {
    loaded.set("parameters", (async () => JSON.parse(new TextDecoder().decode(await fetchBuffer("parameters.json"))))().catch((e) => { loaded.delete("parameters"); throw e; }));
  }
  return loaded.get("parameters");
}
async function loadBins(doc) {
  const key = `bins:${doc.supply_bins_file}`;
  if (!loaded.has(key)) loaded.set(key, (async () => JSON.parse(new TextDecoder().decode(await fetchBuffer(doc.supply_bins_file))))().catch((e) => { loaded.delete(key); throw e; }));
  return loaded.get(key);
}

let costShow = LAYER_LCOE;

function curveChart(scale, current, central, exploratory) {
  const W = 560, H = 260, L = 56, R = 12, T = 12, B = 44, ns = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(ns, "svg");
  for (const [k, v] of Object.entries({ viewBox: `0 0 ${W} ${H}`, class: "cost-chart", role: "img", "aria-label": S.cost_curve_alt })) svg.setAttribute(k, v);
  const add = (tag, attrs, text) => { const e = document.createElementNS(ns, tag); for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, v); if (text !== undefined) e.textContent = text; svg.append(e); return e; };
  const x = (v) => L + (v / (scale.xMax || 1)) * (W - L - R), y = (v) => H - B - (v / (scale.yMax || 1)) * (H - T - B);
  add("line", { x1: L, y1: H - B, x2: W - R, y2: H - B, class: "axis" });
  add("line", { x1: L, y1: T, x2: L, y2: H - B, class: "axis" });
  const path = (pts) => pts.map(([a, b], i) => `${i ? "L" : "M"}${x(a).toFixed(1)} ${y(b).toFixed(1)}`).join(" ");
  if (exploratory) add("path", { d: path(central), class: "curve curve-central", fill: "none" });
  add("path", { d: path(current), class: "curve curve-current", fill: "none" });
  add("text", { x: L, y: H - B + 16, class: "strip-label" }, "0");
  add("text", { x: W - R, y: H - B + 16, "text-anchor": "end", class: "strip-label" }, Math.round(scale.xMax).toLocaleString("en-US"));
  add("text", { x: (L + W - R) / 2, y: H - 6, "text-anchor": "middle", class: "strip-label" }, S.cost_curve_x);
  add("text", { x: L - 6, y: y(scale.yMax) + 4, "text-anchor": "end", class: "strip-label" }, potTwh(scale.yMax));
  add("text", { x: L - 6, y: H - B, "text-anchor": "end", class: "strip-label" }, "0");
  add("text", { x: L + 6, y: T + 10, class: "strip-label" }, S.cost_curve_y);
  return svg;
}

async function costPanel(panel) {
  if (!techs.includes(state.tech)) { state = { ...state, tech: techs[0] }; sync(false); }
  panel.append(el("h2", {}, S.cost_title));
  panel.append(controls([
    { key: "tech", label: S.ctl_tech, options: techs, names: Object.fromEntries(techs.map((t) => [t, S[`tech_${t}`]])) },
    { key: "land", label: S.ctl_land, options: LAND_SCENARIOS, names: Object.fromEntries(LAND_SCENARIOS.map((l) => [l, S[`land_${l}`]])) },
  ]));
  panel.append(note(S.cost_intro));
  const holder = el("div", { class: "cost" });
  panel.append(holder);
  const draw = async () => {
    holder.replaceChildren(stateBox("loading", S.loading));
    try {
      const parameters = await loadParameters();
      const registered = (parameters.countries?.[data.iso3] ?? []).filter((r) => r.technology === state.tech);
      const fixed = Object.fromEntries((parameters.fixed?.[data.iso3] ?? []).filter((r) => r.technology === state.tech).map((r) => [r.name, r.value]));
      if (!ADJUSTABLE.every((k) => registered.some((r) => r.name === k))) { holder.replaceChildren(stateBox("not-evaluable", S.cost_unavailable)); return; }
      const { doc, index, layers } = await loadLayers(state.tech);
      const bins = await loadBins(doc);
      const { CellMap } = await import("./cellmap.mjs");
      const cells = { cf: layers.cf_m0, dist: layers.dist_sub_km, low: layers.degradation_low, high: layers.degradation_high };
      const scales = colourScales(cells, registered, fixed);
      const reference = supplyCurve(bins, nominalOf(registered, fixed), state.land);
      const scale = curveScale(supplyCurve(bins, presetOf(registered, fixed, "S16"), state.land), supplyCurve(bins, presetOf(registered, fixed, "S15"), state.land));
      const centralPoints = curvePoints(reference, scale.xMax);
      const { p: start, rejected } = parametersFrom(registered, fixed, state.params);
      let p = start;
      if (rejected.length) { state = { ...state, params: Object.fromEntries(Object.entries(state.params).filter(([k]) => !rejected.includes(k))) }; sync(false); }

      holder.replaceChildren();
      if (rejected.length) holder.append(el("div", { class: "state-box state-notice", role: "status" }, fill(S.cost_rejected, { names: rejected.map((k) => S[`par_${k}`] ?? k).join(", ") })));
      const mapBox = el("div", { class: "map-holder" }), mapRoot = el("div", { class: "map-root" });
      const lcoeDoc = { ...doc, layers: [...doc.layers, { name: LAYER_LCOE, unit: "USD/MWh", null_value: null }, { name: LAYER_DIFF, unit: "USD/MWh", null_value: null }] };
      const lcoeLayers = { ...layers, [LAYER_LCOE]: Float32Array.from(scales.central), [LAYER_DIFF]: new Float32Array(scales.central.length) };
      const css = (name, fallback) => getComputedStyle(document.documentElement).getPropertyValue(name).trim() || fallback;
      const diffRamp = [css("--class-gain-all", "#2166ac"), css("--class-mixed", "#eeeeee"), css("--class-loss-all", "#b2182b")];
      const labelOf = (name) => (name === LAYER_DIFF ? S.show_lcoe_diff : S.show_lcoe);
      const extentOf = (name, raw) => (name === LAYER_DIFF ? scales.diff ?? raw : scales.lcoe ?? raw);
      const map = new CellMap(mapRoot, { strings: S, rings: data.rings, layer: LAYER_LCOE, extentOf, labelOf }, lcoeDoc, index, lcoeLayers);
      const lcoeRamp = map.ramp;
      current = map;
      mapBox.append(mapRoot);

      // controls: presets and one slider per registered parameter
      const side = el("div", { class: "cost-params" });
      const presetBox = el("div", { class: "cost-presets", role: "group", "aria-label": S.cost_presets });
      const badge = el("p", { class: "cost-preset-name", role: "status" });
      const sliders = new Map();
      const exploratoryNote = el("p", { class: "note cost-exploratory" });
      const chartBox = el("div", { class: "cost-chart-box" });
      const reading = el("p", { class: "cost-reading", role: "status" });
      let readingText = "";

      const refresh = () => {
        const t0 = performance.now();
        const next = lcoeCells(cells.cf, cells.dist, cells.low, cells.high, p);
        const layer = costShow === LAYER_DIFF ? differenceLayer(next, scales.central) : Float32Array.from(next);
        map.grid.layers[costShow] = layer;
        map.ramp = costShow === LAYER_DIFF ? diffRamp : lcoeRamp;
        map.setLayer(costShow);
        const curve = supplyCurve(bins, p, state.land), exploratory = isExploratory(p, registered, fixed);
        chartBox.replaceChildren(curveChart(scale, curvePoints(curve, scale.xMax), centralPoints, exploratory));
        const name = presetName(p, registered, fixed);
        badge.textContent = S[`preset_${name}`] ?? S.preset_custom;
        exploratoryNote.textContent = exploratory ? S.cost_exploratory : "";
        for (const [k, s] of sliders) { s.input.value = String(p[k]); s.value.textContent = formatParam(k, p[k]); }
        const answer = readAtCost(curve, readingText);
        reading.textContent = answer ? fill(S.cost_read_result, { cost: answer.cost.toLocaleString("en-US"), energy: potTwh(answer.twh), capacity: formatGw(answer.gw) }) : readingText.trim() === "" ? "" : S.cost_read_invalid;
        state = { ...state, params: overridesOf(p, registered, fixed) };
        sync(false);
        console.debug(`cost tab: ${(performance.now() - t0).toFixed(1)} ms for ${cells.cf.length} cells`);
      };

      for (const id of PRESETS) {
        const b = el("button", { type: "button" }, S[`preset_${id}`]);
        b.addEventListener("click", () => { p = presetOf(registered, fixed, id); refresh(); });
        presetBox.append(b);
      }
      const reset = el("button", { type: "button", class: "cost-reset" }, S.cost_reset);
      reset.addEventListener("click", () => { p = nominalOf(registered, fixed); refresh(); });
      presetBox.append(reset);
      side.append(el("h3", {}, S.cost_presets), presetBox, badge);

      const list = el("div", { class: "cost-sliders" });
      for (const k of ADJUSTABLE) {
        const r = registered.find((x) => x.name === k), meta = PARAM_META[k], id = `par-${k}`;
        const row = el("div", { class: "cost-row" });
        const input = el("input", { type: "range", id, min: String(r.minimum), max: String(r.maximum), step: meta.whole ? "1" : "any" });
        if (r.minimum === r.maximum) input.setAttribute("disabled", "");
        input.value = String(p[k]);
        const value = el("output", { for: id }, formatParam(k, p[k]));
        input.addEventListener("input", () => {
          const v = Number(input.value), lo = r.minimum, hi = r.maximum;
          p = { ...p, [k]: meta.whole ? Math.round(v) : Math.min(hi, Math.max(lo, Number(v.toPrecision(6)))) };
          requestAnimationFrame(refresh);
        });
        sliders.set(k, { input, value });
        row.append(el("label", { for: id }, S[`par_${k}`]), value, input,
          el("p", { class: "cost-meta" }, fill(S.cost_param_range, { nominal: formatParam(k, r.nominal), low: formatParam(k, r.minimum), high: formatParam(k, r.maximum), unit: r.unit })),
          el("p", { class: "cost-meta" }, fill(S.cost_param_source, { source: r.source, tier: r.tier })),
          el("p", { class: "note" }, S[`par_${k}_why`]));
        list.append(row);
      }
      side.append(list);

      const showForm = el("div", { class: "controls" }), showSel = el("select", { id: "ctl-cost-show" });
      for (const o of SHOWS) { const opt = el("option", { value: o }, S[`show_${o}`]); if (o === costShow) opt.selected = true; showSel.append(opt); }
      showSel.addEventListener("change", () => { costShow = showSel.value; refresh(); });
      showForm.append(el("label", { for: "ctl-cost-show" }, S.ctl_show), showSel);

      const input = el("input", { type: "number", id: "ctl-cost-read", min: "0", step: "any", inputmode: "decimal" });
      input.addEventListener("input", () => { readingText = input.value; refresh(); });
      const readBox = el("div", { class: "cost-read" });
      readBox.append(el("h3", {}, S.cost_read_title), el("label", { for: "ctl-cost-read" }, S.cost_read_label), input, reading);

      holder.append(showForm, note(S.cost_map_note), mapBox, side, el("h3", {}, S.cost_curve_title), chartBox, exploratoryNote, readBox,
        note(S.cost_lower_bound), note(S.cost_not_probability), note(S.cost_only_cost), attribution());
      refresh();
    } catch (e) {
      console.error(e);
      holder.replaceChildren(stateBox("error", S.load_error, draw));
    }
  };
  await draw();
}

function laterPanel(panel, tab) {
  panel.append(stateBox("later", fill(S.tab_later, { tab: S[`tab_${tab}`] })));
}

const PANELS = { overview: overviewPanel, fleet: fleetPanel, potential: potentialPanel, climate: climatePanel, cost: costPanel };

// -- page -----------------------------------------------------------------------------------------------------------------------
function render() {
  if (current) { current.destroy(); current = null; }
  root.replaceChildren();
  if (notices.length) {
    const n = el("div", { class: "state-box state-notice", role: "status" }, fill(S.url_notice, { keys: notices.join(", ") }));
    root.append(n);
  }
  const tablist = el("div", { role: "tablist", class: "tabs", "aria-label": S.tabs_label });
  TABS.forEach((tab) => {
    const b = el("button", { role: "tab", id: `tab-${tab}`, type: "button", "aria-controls": "panel", "aria-selected": String(state.tab === tab), tabindex: state.tab === tab ? "0" : "-1" }, S[`tab_${tab}`]);
    b.addEventListener("click", () => { state = { ...state, tab }; notices = []; sync(true); render(); });
    tablist.append(b);
  });
  tablist.addEventListener("keydown", (e) => {
    const i = TABS.indexOf(state.tab), moves = { ArrowRight: 1, ArrowLeft: -1, Home: -i, End: TABS.length - 1 - i };
    if (!(e.key in moves)) return;
    e.preventDefault();
    state = { ...state, tab: TABS[(i + moves[e.key] + TABS.length) % TABS.length] }; sync(true); render();
    document.getElementById(`tab-${state.tab}`).focus();
  });
  const panel = el("section", { role: "tabpanel", id: "panel", "aria-labelledby": `tab-${state.tab}`, tabindex: "0" });
  root.append(tablist, panel);
  (PANELS[state.tab] ?? ((p) => laterPanel(p, state.tab)))(panel, state);
}

window.addEventListener("popstate", () => { ({ state, notices } = parseState(location.search, stateTechs)); render(); });
if (notices.length) sync(false); // the address is corrected at once; the notice stays on the page
else if (location.search) sync(false);
render();
