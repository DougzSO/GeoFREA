import { buildModel, pathOf, CLASS_TOKEN, formatValue } from "./worldmap-model.mjs";

const read = (id) => JSON.parse(document.getElementById(id).textContent);
const registry = read("data-registry"), boundaries = read("data-boundaries"), metric = read("data-metric"), strings = read("data-strings");
const lang = document.currentScript?.dataset.lang ?? document.querySelector("script[data-lang]").dataset.lang;
const NS = "http://www.w3.org/2000/svg";
const host = document.getElementById("worldmap"), tip = document.getElementById("map-tip");
let selection = "solar_wind";

function draw() {
  const model = buildModel(registry, boundaries, metric, selection, lang, strings);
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
    a.appendChild(p);
    const show = () => { tip.textContent = r.tooltip; };
    a.addEventListener("mouseenter", show); a.addEventListener("focus", show);
    a.addEventListener("mouseleave", () => { tip.textContent = ""; }); a.addEventListener("blur", () => { tip.textContent = ""; });
    svg.appendChild(a);
  }
  host.replaceChildren(svg);
  for (const card of document.querySelectorAll(".card")) {
    const r = model.find((m) => m.iso3 === card.dataset.iso);
    card.querySelector(".card-value").textContent = r && r.value !== null ? `${formatValue(r.value)} (${strings["class_" + r.cls]})` : r ? strings["class_" + r.cls] : "";
  }
  for (const t of document.querySelectorAll(".world-table")) t.hidden = t.dataset.selection !== selection;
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
