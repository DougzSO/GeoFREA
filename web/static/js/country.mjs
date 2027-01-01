// Controller of the country page (V3-10): header, seven tabs, state in the URL, data loaded when a tab opens, designed states.
import { TABS, TECHNOLOGIES, parseState, encodeState } from "./country-state.mjs";
import { parseIndex, parseLayer } from "./cellmap-model.mjs";
import { formatValue, formatShare } from "./worldmap-model.mjs";

const data = JSON.parse(document.getElementById("data-country").textContent);
const S = data.strings;
const root = document.getElementById("country-app");
const techs = data.technologies.length ? data.technologies : TECHNOLOGIES;
const el = (tag, attrs = {}, text) => {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, v);
  if (text !== undefined) e.textContent = text;
  return e;
};
const fill = (tpl, vars) => tpl.replace(/\{(\w+)\}/g, (_, k) => (k in vars ? vars[k] : `{${k}}`));

let { state, notices } = parseState(location.search, techs);
let current = null; // the map of the open tab
const loaded = new Map(); // tab -> promise of its data (each tab loads once, when opened)

function sync(push) {
  const url = location.pathname + encodeState(state, techs) + location.hash;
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

function overviewPanel(panel) {
  const rows = ["solar_wind", "solar", "wind"].map((sel) => [sel, data.metric?.[sel]]).filter(([, r]) => r);
  if (!rows.length) { panel.append(stateBox("not-evaluable", S.not_evaluable_tab)); return; }
  const table = el("table", { class: "figures" });
  table.append(el("caption", {}, S.overview_caption));
  const head = el("tr"); for (const h of [S.col_selection, S.col_value, S.col_members, S.col_coverage]) head.append(el("th", { scope: "col" }, h));
  table.append(head);
  for (const [sel, r] of rows) {
    const tr = el("tr");
    tr.append(el("th", { scope: "row" }, S[`sel_${sel}`]));
    if (r.status !== "value") for (let i = 0; i < 3; i++) tr.append(el("td", { title: S.not_evaluable_tab }, "--"));
    else tr.append(el("td", {}, formatValue(r.value)), el("td", {}, `${r.n_members_found}/${r.n_members_expected}`), el("td", {}, formatShare(r.coverage_share)));
    table.append(tr);
  }
  panel.append(table);
  if (rows.some(([, r]) => r.status !== "value")) panel.append(stateBox("not-evaluable", S.not_evaluable_tab));
}

async function potentialPanel(panel) {
  panel.append(controls([{ key: "tech", label: S.ctl_tech, options: techs, names: Object.fromEntries(techs.map((t) => [t, S[`tech_${t}`]])) }]));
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
      holder.replaceChildren(stateBox("error", S.load_error, draw));
    }
  };
  await draw();
}

function laterPanel(panel, tab) {
  panel.append(stateBox("later", fill(S.tab_later, { tab: S[`tab_${tab}`] })));
}

const PANELS = { overview: overviewPanel, potential: potentialPanel };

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

window.addEventListener("popstate", () => { ({ state, notices } = parseState(location.search, techs)); render(); });
if (notices.length) sync(false); // the address is corrected at once; the notice stays on the page
else if (location.search) sync(false);
render();
