import { test } from "node:test";
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { cpSync, mkdtempSync, readFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";
import { buildModel, buildView, rampOf, selectionFor, formatValue, formatShare, CLASS_TOKEN, SELECTIONS } from "../static/js/worldmap-model.mjs";

const web = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const json = (f) => JSON.parse(readFileSync(join(web, "synthetic_bundle", f), "utf8"));
const registry = json("registry.json"), boundaries = json("boundaries.json"), metric = json("world_metric.json"), fleet = json("world_fleet.json");
const strings = {
  tip_value: "{name}: {value} ({cls}). {negative}/{positive}/{found} {worst} {coverage}", tip_no_data: "nodata", tip_in_preparation: "prep", tip_not_evaluable: "noteval",
  class_loss_all: "LA", class_loss_most: "LM", class_mixed: "MX", class_gain_most: "GM", class_gain_all: "GA", class_not_evaluable: "NE", class_in_preparation: "IP", class_no_data: "ND",
};
const tokens = readFileSync(join(web, "assets", "css", "tokens.css"), "utf8");
const token = (name) => new RegExp(`${name}:\\s*(#[0-9a-fA-F]{6})`).exec(tokens)?.[1];

// The rule of section 3 of the plan: U-09 limit of two thirds, unanimity at one. Independent of the site code.
function ruleClass(neg, pos) {
  const t = 2 / 3 - 1e-9;
  if (neg >= 1 - 1e-9) return "loss_all";
  if (neg >= t) return "loss_most";
  if (pos >= 1 - 1e-9) return "gain_all";
  if (pos >= t) return "gain_most";
  return "mixed";
}

test("every class of the bundle follows the rule of two thirds and unanimity", () => {
  const seen = new Set();
  for (const [iso, sels] of Object.entries(metric.countries)) {
    for (const [sel, m] of Object.entries(sels)) {
      assert.ok(SELECTIONS.includes(sel), `${iso} ${sel}`);
      if (m.status !== "value") { assert.equal(m.class, "not_evaluable"); assert.equal(m.value, null); continue; }
      assert.equal(m.class, ruleClass(m.share_negative, m.share_positive), `${iso} ${sel}`);
      seen.add(m.class);
    }
  }
  assert.deepEqual([...seen].sort(), ["gain_all", "gain_most", "loss_all", "loss_most", "mixed"], "the synthetic bundle exercises every class");
});

test("the model gives the class, value and color of the bundle in the three selections", () => {
  for (const sel of SELECTIONS) {
    for (const lang of ["en", "pt-br"]) {
      const model = buildModel(registry, boundaries, metric, sel, lang, strings);
      assert.equal(model.length, boundaries.countries.length);
      for (const r of model) {
        const reg = registry.countries.find((c) => c.iso3 === r.iso3);
        const m = metric.countries[r.iso3]?.[sel];
        if (!reg) assert.equal(r.cls, "no_data");
        else if (reg.state === "in_preparation") assert.equal(r.cls, "in_preparation");
        else if (!m || m.status !== "value") assert.equal(r.cls, "not_evaluable");
        else {
          assert.equal(r.cls, m.class);
          assert.equal(r.value, m.value);
          assert.equal(r.coverage, m.coverage_share);
          assert.ok(r.tooltip.includes(formatValue(m.value)) && r.tooltip.includes(formatShare(m.coverage_share)));
          assert.equal(r.members.negative + r.members.positive <= r.members.found, true);
        }
        assert.ok(token(CLASS_TOKEN[r.cls]), `${r.cls} has a color token`);
        assert.equal(r.href !== null, reg?.state === "available" && r.cls !== undefined && reg.state === "available");
      }
    }
  }
});

test("colors of the five classes differ and not-evaluable and no-data are gray", () => {
  const five = ["loss_all", "loss_most", "mixed", "gain_most", "gain_all"].map((c) => token(CLASS_TOKEN[c]));
  assert.equal(new Set(five).size, 5);
  assert.equal(token(CLASS_TOKEN.no_data), token(CLASS_TOKEN.not_evaluable));
});

test("null values are shown as --", () => {
  assert.equal(formatValue(null), "--");
  assert.equal(formatShare(undefined), "--");
  assert.equal(formatValue(0.004), "+0.4%");
  assert.equal(formatValue(-0.031), "-3.1%");
});

test("translation files hold no number", () => {
  for (const f of ["en.yaml", "pt-br.yaml"]) {
    const bad = readFileSync(join(web, "i18n", f), "utf8").split(/\r?\n/).filter((l) => /^\s+other:/.test(l) && /\d/.test(l));
    assert.deepEqual(bad, [], f);
  }
});

test("the six texts have at most sixty words and every limit is present", () => {
  for (const f of ["en.yaml", "pt-br.yaml"]) {
    const t = readFileSync(join(web, "i18n", f), "utf8");
    for (const k of ["about_text", "read_text", "notsay_text", "sources_text", "tabs_text", "method_text"]) {
      const v = new RegExp(`^${k}:\\r?\\n\\s+other: "(.*)"`, "m").exec(t)[1];
      assert.ok(v.split(/\s+/).length <= 60, `${f} ${k}`);
    }
    for (let i = 1; i <= 6; i++) assert.match(t, new RegExp(`^limit_${i}:`, "m"));
  }
});

// ---- built page and the script run against a minimal DOM ----
function built() {
  const d = mkdtempSync(join(tmpdir(), "geofrea-map-"));
  for (const n of ["hugo.toml", "i18n", "layouts", "assets", "static", "content", "synthetic_bundle"]) cpSync(join(web, n), join(d, n), { recursive: true });
  cpSync(join(web, "synthetic_bundle"), join(d, "bundle"), { recursive: true });
  execFileSync("hugo", ["--minify", "--panicOnWarning", "--destination", join(d, "public")], { cwd: d, stdio: "pipe" });
  return d;
}

test("the accessible table repeats class and value of the bundle for each country and selection", () => {
  const d = built();
  try {
    const html = readFileSync(join(d, "public", "en", "index.html"), "utf8");
    const tables = [...html.matchAll(/<table[^>]*data-selection="?(\w+)"?[^>]*>(.*?)<\/table>/gs)];
    assert.equal(tables.length, 3);
    for (const [, sel, body] of tables) {
      for (const c of registry.countries) {
        const row = new RegExp(`<tr data-iso="?${c.iso3}"? data-class="?(\\w+)"?>(.*?)</tr>`, "s").exec(body);
        assert.ok(row, `${sel} ${c.iso3}`);
        const m = metric.countries[c.iso3]?.[sel];
        if (c.state === "available" && m?.status === "value") {
          assert.equal(row[1], m.class);
          assert.ok(row[2].includes(formatValue(m.value)), `${sel} ${c.iso3} value`);
        } else {
          assert.equal(row[1], c.state === "in_preparation" ? "in_preparation" : "not_evaluable");
          assert.ok(row[2].includes("--"));
        }
      }
    }
    assert.equal((html.match(/<li>[^<]*(Color shows agreement|Hydro is outside this metric)/g) ?? []).length, 2);
    assert.equal((html.match(/<ul class="?limits"?>/g) ?? []).length, 1);
    assert.match(html, /<legend>Technology<\/legend>/);
  } finally { rmSync(d, { recursive: true, force: true }); }
});

function fakeDom(d, selection = "solar_wind") {
  const html = readFileSync(join(d, "public", "en", "index.html"), "utf8");
  const byId = {};
  for (const id of ["data-registry", "data-boundaries", "data-metric", "data-fleet", "data-strings"]) {
    byId[id] = { textContent: new RegExp(`id="?${id}"?>(.*?)</script>`, "s").exec(html)[1] };
  }
  const el = (tag) => ({ tag, attrs: {}, children: [], listeners: {}, hidden: false, textContent: "", style: {}, dataset: {}, cells: [],
    setAttribute(k, v) { this.attrs[k] = String(v); }, appendChild(c) { this.children.push(c); },
    replaceChildren(...c) { this.children = c; }, addEventListener(t, f) { (this.listeners[t] ??= []).push(f); },
    click() { this.clicked = true; }, focus() { this.focused = true; }, querySelector() { return { textContent: "" }; },
    createCaption() { this.caption = el("caption"); return this.caption; },
    createTHead() { return { insertRow: () => { const r = el("tr"); this.head = r; return r; } }; },
    createTBody() { const b = this; b.rows = []; return { insertRow: () => { const r = el("tr"); b.rows.push(r); return r; } }; },
    insertCell() { const c = el("td"); this.cells.push(c); return c; } });
  const host = el("div"), tip = el("p");
  const cards = [...html.matchAll(/<li class="?card"? data-iso="?(\w+)"? data-name="([^"]*)"/g)].map((m) => {
    const card = el("li"); card.dataset = { iso: m[1], name: m[2] }; card.link = el("a"); card.valueEl = el("span");
    card.querySelector = (s) => (s === "a" ? card.link : card.valueEl); return card;
  });
  const radios = ["solar_wind", "hydro", "solar", "wind"].map((v) => { const r = el("input"); r.value = v; return r; });
  const views = { solar_wind: "gap worst", hydro: "fleet", solar: "gap worst fleet", wind: "gap worst fleet" };
  const labels = radios.map((r) => { const l = el("label"); l.dataset = { views: views[r.value] }; l.querySelector = () => r; return l; });
  const tabs = ["gap", "worst", "agreement", "coverage", "fleet"].map((v) => { const t = el("button"); t.dataset = { view: v }; byId["tab-" + v] = t; return t; });
  for (const id of ["view-note", "legend-ramp", "legend-classes", "ramp-title", "ramp-mid", "ramp-min", "ramp-max", "view-table"]) byId[id] = el("div");
  const tables = SELECTIONS.map((v) => { const t = el("table"); t.dataset = { selection: v }; return t; });
  byId.worldmap = host; byId["map-tip"] = tip;
  const document = {
    currentScript: null,
    getElementById: (id) => byId[id],
    createElementNS: (_, t) => el(t),
    querySelector: () => ({ dataset: { lang: "en" }, style: {} }),
    createElement: (t) => el(t),
    querySelectorAll: (s) => {
      if (s === ".card") return cards;
      if (s === ".card:not([hidden])") return cards.filter((c) => !c.hidden);
      if (s === ".card:not([hidden]) a") return cards.filter((c) => !c.hidden && c.linkable).map((c) => c.link);
      if (s === 'input[name="selection"]') return radios;
      if (s === ".world-table") return tables;
      if (s === "#view-tabs [role=tab]") return tabs;
      if (s === ".selector label[data-views]") return labels;
      return [];
    },
  };
  return { document, host, cards, radios, tables, tip, tabs, byId };
}

async function runScript(dom) {
  globalThis.document = dom.document;
  globalThis.location = { search: "", pathname: "/", hash: "" };
  globalThis.history = { replaceState() {} };
  await import(pathToFileURL(join(web, "static", "js", "worldmap.mjs")).href + `?t=${Math.random()}`);
}

test("the drawn map gives every country a focusable element with the bundle class, in the three selections", async () => {
  const d = built();
  try {
    const dom = fakeDom(d);
    await runScript(dom);
    for (const sel of SELECTIONS) {
      const radio = dom.radios.find((r) => r.value === sel);
      if (sel !== "solar_wind") radio.listeners.change[0]();
      const svg = dom.host.children[0];
      assert.equal(svg.children.length, boundaries.countries.length);
      for (const a of svg.children) {
        const iso = a.attrs["data-iso"];
        const reg = registry.countries.find((c) => c.iso3 === iso);
        const m = metric.countries[iso]?.[sel];
        const expected = !reg ? "no_data" : reg.state === "in_preparation" ? "in_preparation" : m?.status === "value" ? m.class : "not_evaluable";
        assert.equal(a.attrs["data-class"], expected, `${sel} ${iso}`);
        assert.equal(a.children[0].attrs.class, `c-${expected}`);
        assert.equal(a.attrs.tabindex, "0", "reachable by keyboard");
        assert.ok(a.attrs["aria-label"].length > 0);
        assert.equal("href" in a.attrs, reg?.state === "available");
        a.listeners.focus[0]();
        assert.equal(dom.tip.textContent, a.attrs["aria-label"], "focus shows the tooltip like hover");
      }
      assert.deepEqual(dom.tables.map((t) => t.hidden), SELECTIONS.map((s) => s !== sel));
    }
  } finally { rmSync(d, { recursive: true, force: true }); }
});

// ---- Views of the map: each colour is the class or the value of the bundle, in the three tabs. ----
const viewStrings = { ...strings, tip_agreement: "{name}: {value} {negative}/{found}", tip_coverage: "{name}: {value}", tip_worst: "{name}: {worst} {value} {found}", tip_fleet: "{name}: {value} ({cls}) {negative}/{positive}/{found} {worst}" };
const data = { registry, boundaries, metric, fleet };

test("the worst-member view paints the worst case of the bundle on a diverging ramp", () => {
  for (const sel of SELECTIONS) {
    const recs = buildView("worst", data, sel, "en", viewStrings);
    const ramp = recs.filter((r) => r.cls === "ramp");
    assert.ok(ramp.length > 0, sel);
    for (const r of ramp) {
      const row = metric.countries[r.iso3][sel];
      assert.equal(r.value, row.worst_case);
      assert.ok(r.ramp.pct >= 0 && r.ramp.pct <= 100);
      assert.equal(r.ramp.token, row.worst_case < 0 ? CLASS_TOKEN.loss_all : CLASS_TOKEN.gain_all);
    }
    const { min } = rampOf(recs.map((r) => ({ ...r })));
    const strongest = ramp.find((r) => r.value === min);
    if (min < 0) assert.equal(strongest.ramp.pct, 100, "the largest loss takes the full colour");
  }
});

test("the fleet view paints the class of the bundle and keeps the reason where it is not evaluated", () => {
  for (const sel of ["hydro", "solar", "wind"]) {
    for (const r of buildView("fleet", data, sel, "en", viewStrings)) {
      const reg = registry.countries.find((c) => c.iso3 === r.iso3);
      const row = fleet.countries[r.iso3]?.[sel];
      if (!reg) assert.equal(r.cls, "no_data");
      else if (reg.state === "in_preparation") assert.equal(r.cls, "in_preparation");
      else if (row.status === "value") {
        assert.equal(r.cls, row.class, `${sel} ${r.iso3}`);
        assert.equal(r.value, row.value);
        assert.equal(r.tooltip.includes(`${row.n_members}`), true);
      } else {
        assert.equal(r.cls, "not_evaluable");
        assert.equal(r.tooltip.includes(row.reason), true, "the reason is in the tooltip");
      }
    }
  }
});

test("the class of a fleet row follows the rule of two thirds over the signs of the members", () => {
  for (const rows of Object.values(fleet.countries)) for (const row of Object.values(rows)) {
    if (row.status !== "value") continue;
    assert.equal(row.class, ruleClass(row.share_negative, row.share_positive));
  }
});

test("a selection that the view does not have falls to its first one; an unknown view or selection is refused", () => {
  assert.equal(selectionFor("fleet", "solar_wind"), "hydro");
  assert.equal(selectionFor("gap", "hydro"), "solar_wind");
  assert.equal(selectionFor("fleet", "wind"), "wind");
  assert.throws(() => buildView("nope", data, "solar", "en", viewStrings));
  assert.throws(() => buildView("fleet", data, "solar_wind", "en", viewStrings));
});

test("the tabs switch what the drawn map shows, with the table and the legend following", async () => {
  const d = built();
  try {
    const dom = fakeDom(d);
    await runScript(dom);
    const tab = (v) => dom.tabs.find((t) => t.dataset.view === v);
    tab("fleet").listeners.click[0]();
    assert.equal(tab("fleet").attrs["aria-selected"], "true");
    assert.equal(tab("gap").attrs["aria-selected"], "false");
    for (const a of dom.host.children[0].children) {
      const row = fleet.countries[a.attrs["data-iso"]]?.hydro;
      if (row?.status === "value") assert.equal(a.attrs["data-class"], row.class);
    }
    assert.equal(dom.byId["view-table"].hidden, false);
    assert.equal(dom.tables.every((t) => t.hidden), true);
    tab("worst").listeners.click[0]();
    assert.equal(dom.byId["legend-ramp"].hidden, false);
    assert.equal(dom.byId["legend-classes"].hidden, true);
    assert.ok(dom.host.children[0].children.some((a) => a.children[0].style.fill?.startsWith("color-mix")));
    tab("gap").listeners.click[0]();
    assert.equal(dom.byId["view-table"].hidden, true);
    assert.equal(dom.byId["legend-ramp"].hidden, true);
    tab("gap").listeners.keydown[0]({ key: "ArrowRight", preventDefault() {} });
    assert.equal(tab("worst").attrs["aria-selected"], "true", "arrow keys move between tabs");
  } finally { rmSync(d, { recursive: true, force: true }); }
});

test("the share views paint the share of the bundle on an absolute scale", () => {
  for (const sel of SELECTIONS) {
    for (const [view, field, token] of [["agreement", "share_negative", CLASS_TOKEN.loss_all], ["coverage", "coverage_share", "--color-accent"]]) {
      const recs = buildView(view, data, sel, "en", viewStrings);
      const ramp = recs.filter((r) => r.cls === "ramp");
      assert.ok(ramp.length > 0, `${view} ${sel}`);
      for (const r of ramp) {
        const row = metric.countries[r.iso3][sel];
        assert.equal(r.value, row[field]);
        assert.equal(r.ramp.pct, Math.round(row[field] * 100));
        assert.equal(r.ramp.token, token);
        assert.equal(r.valueText, formatShare(row[field]));
      }
      for (const r of recs.filter((x) => x.cls !== "ramp")) assert.ok(["no_data", "in_preparation", "not_evaluable"].includes(r.cls));
    }
  }
});
