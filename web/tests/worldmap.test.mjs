import { test } from "node:test";
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { cpSync, mkdtempSync, readFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";
import { buildModel, formatValue, formatShare, CLASS_TOKEN, SELECTIONS } from "../static/js/worldmap-model.mjs";

const web = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const json = (f) => JSON.parse(readFileSync(join(web, "synthetic_bundle", f), "utf8"));
const registry = json("registry.json"), boundaries = json("boundaries.json"), metric = json("world_metric.json");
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

test("the four texts have at most sixty words and every limit is present", () => {
  for (const f of ["en.yaml", "pt-br.yaml"]) {
    const t = readFileSync(join(web, "i18n", f), "utf8");
    for (const k of ["about_text", "read_text", "notsay_text", "sources_text"]) {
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
  for (const id of ["data-registry", "data-boundaries", "data-metric", "data-strings"]) {
    byId[id] = { textContent: new RegExp(`id="?${id}"?>(.*?)</script>`, "s").exec(html)[1] };
  }
  const el = (tag) => ({ tag, attrs: {}, children: [], listeners: {}, hidden: false, textContent: "",
    setAttribute(k, v) { this.attrs[k] = String(v); }, appendChild(c) { this.children.push(c); },
    replaceChildren(...c) { this.children = c; }, addEventListener(t, f) { (this.listeners[t] ??= []).push(f); },
    click() { this.clicked = true; }, querySelector() { return { textContent: "" }; } });
  const host = el("div"), tip = el("p"), search = el("input"), none = el("p");
  search.value = "";
  const cards = [...html.matchAll(/<li class="?card"? data-iso="?(\w+)"? data-name="([^"]*)"/g)].map((m) => {
    const card = el("li"); card.dataset = { iso: m[1], name: m[2] }; card.link = el("a"); card.valueEl = el("span");
    card.querySelector = (s) => (s === "a" ? card.link : card.valueEl); return card;
  });
  const radios = SELECTIONS.map((v) => { const r = el("input"); r.value = v; return r; });
  const tables = SELECTIONS.map((v) => { const t = el("table"); t.dataset = { selection: v }; return t; });
  byId.worldmap = host; byId["map-tip"] = tip; byId["country-search"] = search; byId["search-none"] = none;
  const document = {
    currentScript: null,
    getElementById: (id) => byId[id],
    createElementNS: (_, t) => el(t),
    querySelector: () => ({ dataset: { lang: "en" } }),
    querySelectorAll: (s) => {
      if (s === ".card") return cards;
      if (s === ".card:not([hidden])") return cards.filter((c) => !c.hidden);
      if (s === ".card:not([hidden]) a") return cards.filter((c) => !c.hidden && c.linkable).map((c) => c.link);
      if (s === 'input[name="selection"]') return radios;
      if (s === ".world-table") return tables;
      return [];
    },
  };
  return { document, host, search, cards, radios, tables, tip, none };
}

async function runScript(dom) {
  globalThis.document = dom.document;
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

test("the search narrows the cards and Enter opens a single match", async () => {
  const d = built();
  try {
    const dom = fakeDom(d);
    await runScript(dom);
    dom.cards.forEach((c) => { c.linkable = c.dataset.iso !== "XCC"; });
    dom.search.value = "boreal";
    dom.search.listeners.input[0]();
    assert.deepEqual(dom.cards.filter((c) => !c.hidden).map((c) => c.dataset.iso), ["XBB"]);
    dom.search.listeners.keydown[0]({ key: "Enter" });
    assert.equal(dom.cards.find((c) => c.dataset.iso === "XBB").link.clicked, true);
    dom.search.value = "zzz"; dom.search.listeners.input[0]();
    assert.equal(dom.none.hidden, false);
  } finally { rmSync(d, { recursive: true, force: true }); }
});
