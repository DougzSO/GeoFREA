import { buildView, pathOf, rampOf, selectionFor, VIEWS, formatValue } from "./worldmap-model.mjs";

const read = (id) => JSON.parse(document.getElementById(id).textContent);
const registry = read("data-registry"), boundaries = read("data-boundaries"), metric = read("data-metric"), fleet = read("data-fleet"), strings = read("data-strings");
const data = { registry, boundaries, metric, fleet };
const lang = document.currentScript?.dataset.lang ?? document.querySelector("script[data-lang]").dataset.lang;
const NS = "http://www.w3.org/2000/svg";
const host = document.getElementById("worldmap"), tip = document.getElementById("map-tip");
const params = new URLSearchParams(location.search);
let view = VIEWS.includes(params.get("view")) ? params.get("view") : "gap";
let selection = selectionFor(view, params.get("sel") ?? "solar_wind");
const pct = (v) => formatValue(v);

function draw() {
  const model = buildView(view, data, selection, lang, strings);
  const svg = document.createElementNS(NS, "svg");
  svg.setAttribute("viewBox", "0 0 360 180");
  svg.setAttribute("class", "worldmap-svg");
  for (const r of model) {
    const a = document.createElementNS(NS, "a");
    if (r.href) a.setAttribute("href", `countries/${r.href}/`);
    a.setAttribute("tabindex", "0");
    a.setAttribute("aria-label", r.tooltip);
    a.setAttribute("data-iso", r.iso3);
    a.setAttribute("data-class", r.cls);
    const p = document.createElementNS(NS, "path");
    p.setAttribute("d", pathOf(r.rings));
    p.setAttribute("class", `c-${r.cls}`);
    if (r.ramp) p.style.fill = `color-mix(in srgb, var(${r.ramp.token}) ${r.ramp.pct}%, var(--class-mixed))`;
    a.appendChild(p);
    const show = () => { tip.textContent = r.tooltip; };
    a.addEventListener("mouseenter", show); a.addEventListener("focus", show);
    a.addEventListener("mouseleave", () => { tip.textContent = ""; }); a.addEventListener("blur", () => { tip.textContent = ""; });
    svg.appendChild(a);
  }
  host.replaceChildren(svg);
  for (const card of document.querySelectorAll(".card")) {
    const r = model.find((m) => m.iso3 === card.dataset.iso);
    const label = r && r.cls !== "ramp" ? strings["class_" + r.cls] : "";
    card.querySelector(".card-value").textContent = r && r.value !== null ? `${r.valueText}${label ? ` (${label})` : ""}` : label;
  }
  syncControls(model);
}

// Tabs, selector, note, legend and the accessible table follow the view; the server table serves the first view.
function syncControls(model) {
  for (const tab of document.querySelectorAll("#view-tabs [role=tab]")) {
    const on = tab.dataset.view === view;
    tab.setAttribute("aria-selected", String(on));
    tab.tabIndex = on ? 0 : -1;
  }
  for (const label of document.querySelectorAll(".selector label[data-views]")) {
    const ok = label.dataset.views.split(" ").includes(view);
    label.hidden = !ok;
    label.querySelector("input").checked = ok && label.querySelector("input").value === selection;
  }
  document.getElementById("view-note").textContent = strings["note_" + view];
  const ramp = view === "worst";
  document.getElementById("legend-ramp").hidden = !ramp;
  document.getElementById("legend-classes").hidden = ramp;
  if (ramp) {
    const { min, max } = rampOf(model.map((r) => ({ ...r })));
    document.getElementById("ramp-min").textContent = pct(min);
    document.getElementById("ramp-max").textContent = pct(max);
    document.querySelector("#legend-ramp .ramp-bar").style.background = max > 0
      ? "linear-gradient(to right, var(--class-loss-all), var(--class-mixed) 50%, var(--class-gain-all))"
      : "linear-gradient(to right, var(--class-loss-all), var(--class-mixed))";
  }
  for (const t of document.querySelectorAll(".world-table")) t.hidden = view !== "gap" || t.dataset.selection !== selection;
  const host2 = document.getElementById("view-table");
  host2.hidden = view === "gap";
  host2.replaceChildren(...(view === "gap" ? [] : [viewTable(model)]));
  const next = new URLSearchParams(location.search);
  next.set("view", view); next.set("sel", selection);
  history.replaceState(null, "", `${location.pathname}?${next}${location.hash}`);
}

function viewTable(model) {
  const table = document.createElement("table");
  table.className = "world-table";
  const cap = table.createCaption();
  cap.textContent = `${strings.table_title}: ${strings["view_" + view]}, ${strings["sel_" + selection]}`;
  const head = table.createTHead().insertRow();
  for (const key of ["table_country", "table_value", "table_class"]) {
    const th = document.createElement("th"); th.scope = "col"; th.textContent = strings[key]; head.appendChild(th);
  }
  const body = table.createTBody();
  for (const r of model) {
    const row = body.insertRow();
    const th = document.createElement("th"); th.scope = "row"; th.textContent = r.name; row.appendChild(th);
    row.insertCell().textContent = r.valueText || "--";
    row.insertCell().textContent = r.cls === "ramp" ? strings.view_worst : strings["class_" + r.cls];
    row.dataset.iso = r.iso3; row.dataset.class = r.cls;
  }
  return table;
}

function setView(next, focus) {
  view = next;
  selection = selectionFor(view, selection);
  draw();
  if (focus) document.getElementById("tab-" + view).focus();
}
const tabs = [...document.querySelectorAll("#view-tabs [role=tab]")];
for (const tab of tabs) {
  tab.addEventListener("click", () => setView(tab.dataset.view, false));
  tab.addEventListener("keydown", (e) => {
    const i = tabs.indexOf(tab);
    const to = { ArrowRight: i + 1, ArrowLeft: i - 1, Home: 0, End: tabs.length - 1 }[e.key];
    if (to === undefined) return;
    e.preventDefault();
    setView(tabs[(to + tabs.length) % tabs.length].dataset.view, true);
  });
}

for (const radio of document.querySelectorAll('input[name="selection"]')) {
  radio.addEventListener("change", () => { selection = radio.value; draw(); });
}

const search = document.getElementById("country-search"), none = document.getElementById("search-none");
search.addEventListener("input", () => {
  const q = search.value.trim().toLowerCase();
  let shown = 0;
  for (const card of document.querySelectorAll(".card")) {
    const ok = !q || card.dataset.name.toLowerCase().includes(q);
    card.hidden = !ok;
    if (ok) shown += 1;
  }
  none.hidden = shown > 0;
});
search.addEventListener("keydown", (e) => {
  if (e.key !== "Enter") return;
  const open = [...document.querySelectorAll(".card:not([hidden]) a")];
  if (open.length === 1) open[0].click();
});
draw();
