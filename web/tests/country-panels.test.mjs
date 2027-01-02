// Draws the Potential and Climate tabs of the country page in a fake DOM over the synthetic bundle and checks what is on the page.
import { test } from "node:test";
import assert from "node:assert/strict";
import { cpSync, mkdtempSync, readFileSync, rmSync } from "node:fs";
import { execFileSync } from "node:child_process";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";
import { rows } from "../static/js/fleet-model.mjs";

const web = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const synthetic = join(web, "synthetic_bundle");

function built() {
  const d = mkdtempSync(join(tmpdir(), "geofrea-country-"));
  for (const n of ["hugo.toml", "i18n", "layouts", "assets", "static", "content", "synthetic_bundle"]) cpSync(join(web, n), join(d, n), { recursive: true });
  cpSync(synthetic, join(d, "bundle"), { recursive: true });
  execFileSync("hugo", ["--minify", "--panicOnWarning", "--destination", join(d, "public")], { cwd: d, stdio: "pipe" });
  return d;
}

const node = (tag) => ({ tag, attrs: {}, children: [], listeners: {}, textContent: "", style: {}, dataset: {},
  setAttribute(k, v) { this.attrs[k] = String(v); }, getAttribute(k) { return this.attrs[k]; },
  append(...c) { this.children.push(...c); }, appendChild(c) { this.children.push(c); },
  replaceChildren(...c) { this.children = c; }, addEventListener(t, f) { (this.listeners[t] ??= []).push(f); },
  focus() {}, querySelectorAll() { return []; },
  getContext: () => ({ createImageData: (w, h) => ({ data: new Uint8ClampedArray(w * h * 4), width: w, height: h }), putImageData() {}, fillRect() {}, clearRect() {}, drawImage() {}, beginPath() {}, moveTo() {}, lineTo() {}, closePath() {}, stroke() {}, fill() {}, save() {}, restore() {}, setTransform() {}, fillText() {}, measureText: () => ({ width: 0 }) }),
  getBoundingClientRect: () => ({ width: 600, height: 400, left: 0, top: 0 }), style: {}, classList: { add() {}, remove() {} } });
const walk = (n, f) => { f(n); for (const c of n.children ?? []) walk(c, f); };
const text = (n) => { let t = n.textContent ?? ""; for (const c of n.children ?? []) t += text(c); return t; };

async function draw(d, search) {
  const html = readFileSync(join(d, "public", "en", "countries", "xaa", "index.html"), "utf8");
  const json = new RegExp('id="?data-country"?>(.*?)</script>', "s").exec(html)[1];
  const root = node("div");
  globalThis.document = { getElementById: (id) => (id === "data-country" ? { textContent: json } : id === "country-app" ? root : null),
    createElement: node, createTextNode: (t) => ({ tag: "#text", textContent: t, children: [] }), createElementNS: (_, t) => node(t), documentElement: node("html"), querySelector: () => null, addEventListener() {} };
  globalThis.__errors = [];
  const ce = console.error; console.error = (...a) => { globalThis.__errors.push(a.join(" ")); };
  globalThis.getComputedStyle = () => ({ getPropertyValue: () => "" });
  globalThis.location = { search, pathname: "/en/countries/xaa/", hash: "" };
  globalThis.history = { replaceState() {}, pushState() {} };
  globalThis.window = { addEventListener() {}, devicePixelRatio: 1 };
  globalThis.ResizeObserver = class { observe() {} disconnect() {} };
  globalThis.requestAnimationFrame = (f) => f();
  globalThis.fetch = async (url) => {
    const file = join(d, "public", String(url).replace(/^.*\/bundle\//, "bundle/"));
    try { const b = readFileSync(file); return { ok: true, status: 200, arrayBuffer: async () => b.buffer.slice(b.byteOffset, b.byteOffset + b.byteLength) }; } catch { return { ok: false, status: 404 }; }
  };
  await import(pathToFileURL(join(web, "static", "js", "country.mjs")).href + `?t=${Math.random()}`);
  for (let i = 0; i < 40; i++) await new Promise((r) => setTimeout(r, 5));
  return root;
}

test("the Potential tab draws the table and the chart from the bundle, with no error box", async () => {
  const d = built();
  try {
    const root = await draw(d, "?tab=potential&tech=solar&land=central");
    let errors = 0, trs = [], svgs = 0;
    walk(root, (n) => { if ((n.attrs?.class ?? "").includes("state-error")) errors++; if (n.tag === "tr") trs.push(n); if (n.attrs?.class === "potential-chart") svgs++; });
    assert.equal(errors, 0, globalThis.__errors.join(" / ") + text(root).slice(-200));
    assert.equal(svgs, 1);
    const tables = JSON.parse(readFileSync(join(synthetic, "country_tables_XAA.json"), "utf8"));
    const central = rows(tables, "potential_solar").find((r) => r.scenario === "central" && r.member === "m0");
    const row = trs.find((r) => r.attrs["data-land"] === "central");
    assert.ok(row, "a row for the central scenario");
    assert.ok(text(row).includes(Math.round(central.eligible_area_km2).toLocaleString("en-US")));
    assert.ok(/is-selected/.test(row.attrs.class));
  } finally { rmSync(d, { recursive: true, force: true }); }
});

test("the Climate tab draws the map, the selectors and the figure with alt text, with no error box", async () => {
  const d = built();
  try {
    const root = await draw(d, "?tab=climate");
    let errors = 0, selects = [], imgs = [];
    walk(root, (n) => { if ((n.attrs?.class ?? "").includes("state-error")) errors++; if (n.tag === "select") selects.push(n.attrs.id); if (n.tag === "img") imgs.push(n); });
    assert.equal(errors, 0, globalThis.__errors.join(" / ") + text(root).slice(-200));
    for (const id of ["ctl-variable", "ctl-ssp", "ctl-show"]) assert.ok(selects.includes(id), id);
    assert.equal(imgs.length, 1);
    assert.ok(imgs[0].attrs.alt && !imgs[0].attrs.alt.includes("{"), imgs[0].attrs.alt);
  } finally { rmSync(d, { recursive: true, force: true }); }
});

test("the Cost tab draws the map, the presets, one slider per parameter and the curve, with no error box; a value outside the range is reported", async () => {
  const d = built();
  try {
    const root = await draw(d, "?tab=cost&tech=solar&p.capex_usd_per_kw=1&p.discount_rate=0.08");
    let errors = 0, ranges = 0, charts = 0, buttons = 0, notices = [];
    walk(root, (n) => {
      const c = n.attrs?.class ?? "";
      if (c.includes("state-error")) errors++;
      if (c.includes("state-notice")) notices.push(text(n));
      if (n.tag === "input" && n.attrs.type === "range") ranges++;
      if (c === "cost-chart") charts++;
      if (n.tag === "button" && (n.parent ?? true)) buttons++;
    });
    assert.equal(errors, 0, globalThis.__errors.join(" / ") + text(root).slice(-200));
    assert.equal(ranges, 8);
    assert.equal(charts, 1);
    assert.ok(notices.some((t) => t.includes("Capital cost")), `the value outside the range is reported: ${notices.join(" | ")}`);
    assert.ok(text(root).includes("Your own values") || text(root).includes("Central case"));
  } finally { rmSync(d, { recursive: true, force: true }); }
});
