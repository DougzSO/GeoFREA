import { test } from "node:test";
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { cpSync, existsSync, mkdtempSync, readFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import {
  makeGrid, makeView, toPixel, fromPixel, cellRect, cellAt, positionOf, valueAt, extent, zoomAt, panBy, scaleBar, rampColour, makeFrame, inRings,
  parseIndex, parseLayer, scaleOf, MAX_ZOOM,
} from "../static/js/cellmap-model.mjs";
import { parseState, encodeState, DEFAULTS, TABS } from "../static/js/country-state.mjs";

const web = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const bundle = join(web, "synthetic_bundle");
const buf = (f) => { const b = readFileSync(join(bundle, f)); return b.buffer.slice(b.byteOffset, b.byteOffset + b.byteLength); };

// A known 4 x 3 grid at 0.05 degrees, cells (0,0), (0,2), (3,1), (3,2) only; the top left corner is (lon 10, lat 5).
const doc = {
  step_deg: 0.05, origin_lon: 10, origin_lat: 5, rows: 4, cols: 3, n_cells: 4,
  layers: [{ name: "v", unit: "km", null_value: -9999 }],
};
const grid = () => makeGrid(doc, Int32Array.of(0, 2, 10, 11), { v: Float32Array.of(1, -9999, 3, 4) });
const near = (a, b, e = 1e-6) => assert.ok(Math.abs(a - b) <= e, `${a} vs ${b}`);

test("known cells land on the expected pixel, corners included", () => {
  const g = grid();
  const view = makeView(g, 600, 400);
  // the four corners of the grid, computed by hand from the projection: x = w/2 + (lon - cx) cos(lat) k, y = h/2 + (cy - lat) k
  const k = scaleOf(view), cos = g.cosLat;
  const cx = 10 + 0.075, cy = 5 - 0.1;
  const corner = (lon, lat) => [300 + (lon - cx) * cos * k, 200 + (cy - lat) * k];
  const nw = toPixel(view, g, 10, 5), se = toPixel(view, g, 10.15, 4.8), ne = toPixel(view, g, 10.15, 5), sw = toPixel(view, g, 10, 4.8);
  for (const [got, want] of [[nw, corner(10, 5)], [se, corner(10.15, 4.8)], [ne, corner(10.15, 5)], [sw, corner(10, 4.8)]]) { near(got[0], want[0]); near(got[1], want[1]); }
  // cell (0,0) starts at the north west corner, cell (3,2) ends at the south east corner
  const a = cellRect(view, g, 0, 0), z = cellRect(view, g, 3, 2);
  near(a.x, nw[0]); near(a.y, nw[1]); near(z.x + z.w, se[0]); near(z.y + z.h, se[1]);
  near(a.w, 0.05 * cos * k); near(a.h, 0.05 * k);
  // the grid fits the canvas on both axes
  assert.ok(nw[0] >= 0 && nw[1] >= 0 && se[0] <= 600 && se[1] <= 400);
});

test("a pixel inside a cell returns that cell, the pixel just outside the grid returns none", () => {
  const g = grid(), view = makeView(g, 600, 400);
  for (const [row, col, i] of [[0, 0, 0], [0, 2, 1], [3, 1, 2], [3, 2, 3]]) {
    const r = cellRect(view, g, row, col);
    for (const [fx, fy] of [[0.01, 0.01], [0.5, 0.5], [0.99, 0.99]]) {
      const c = cellAt(view, g, r.x + r.w * fx, r.y + r.h * fy);
      assert.deepEqual([c.row, c.col, c.i], [row, col, i]);
    }
  }
  const hole = cellRect(view, g, 1, 1), c = cellAt(view, g, hole.x + hole.w / 2, hole.y + hole.h / 2);
  assert.equal(c.i, -1); // inside the grid, not a candidate
  const nw = toPixel(view, g, 10, 5);
  assert.equal(cellAt(view, g, nw[0] - 1, nw[1] + 1), null);
  assert.equal(cellAt(view, g, nw[0] + 1, nw[1] - 1), null);
  assert.equal(positionOf(g, 10), 2);
  assert.equal(positionOf(g, 5), -1);
});

test("projection and its inverse agree, and the cos(latitude) scaling is the one of the central latitude", () => {
  const g = grid(), view = makeView(g, 800, 500);
  const [x, y] = toPixel(view, g, 10.06, 4.9), [lon, lat] = fromPixel(view, g, x, y);
  near(lon, 10.06, 1e-9); near(lat, 4.9, 1e-9);
  near(g.cosLat, Math.cos(((5 - 0.1) * Math.PI) / 180), 1e-12);
  // a far northern country: cells are narrower than tall by cos(lat)
  const n = makeGrid({ ...doc, origin_lat: 60.1 }, Int32Array.of(0, 2, 10, 11), { v: new Float32Array(4) });
  const r = cellRect(makeView(n, 600, 400), n, 0, 0);
  near(r.w / r.h, Math.cos(((60.1 - 0.1) * Math.PI) / 180), 1e-9);
});

test("null values are null, the extent skips them and the colour ramp is monotone at its ends", () => {
  const g = grid();
  assert.equal(valueAt(g, "v", 1), null);
  assert.equal(valueAt(g, "v", 0), 1);
  assert.equal(valueAt(g, "v", -1), null);
  assert.deepEqual(extent(g, "v"), [1, 4]);
  const allNull = makeGrid(doc, Int32Array.of(0, 2, 10, 11), { v: new Float32Array(4).fill(-9999) });
  assert.equal(extent(allNull, "v"), null);
  assert.deepEqual(rampColour(["#000000", "#ffffff"], 0), [0, 0, 0]);
  assert.deepEqual(rampColour(["#000000", "#ffffff"], 1), [255, 255, 255]);
  assert.deepEqual(rampColour(["#000000", "#ffffff"], 0.5), [128, 128, 128]);
});

test("a layer or an index with the wrong size is refused", () => {
  assert.throws(() => makeGrid(doc, Int32Array.of(0, 2, 10), { v: new Float32Array(3) }), /index holds 3/);
  assert.throws(() => makeGrid(doc, Int32Array.of(0, 2, 10, 11), { v: new Float32Array(3) }), /layer v holds 3/);
});

test("zoom keeps the point under the cursor, has limits and the pan keeps the centre inside the grid", () => {
  const g = grid(), view = makeView(g, 600, 400);
  const p = [420, 150], before = fromPixel(view, g, ...p);
  const z = zoomAt(view, g, p[0], p[1], 2);
  assert.equal(z.zoom, 2);
  const after = fromPixel(z, g, ...p);
  near(after[0], before[0], 1e-9); near(after[1], before[1], 1e-9);
  let v = view;
  for (let i = 0; i < 30; i++) v = zoomAt(v, g, 300, 200, 2);
  assert.equal(v.zoom, MAX_ZOOM);
  assert.equal(zoomAt(view, g, 300, 200, 0.5).zoom, 1);
  const far = panBy(view, g, 1e6, -1e6);
  assert.ok(far.cx >= 10 && far.cx <= 10.15 && far.cy <= 5 && far.cy >= 4.8);
});

test("the scale bar is a round distance whose length is the true length at the central latitude", () => {
  const g = grid(), view = makeView(g, 600, 400);
  const bar = scaleBar(view, g, 100);
  assert.ok([1, 2, 5, 10, 20, 50, 100, 200, 500, 1000].includes(bar.km));
  // along a parallel: km = degrees of longitude * 111.195 * cos(lat); pixels = degrees * cos(lat) * k
  const km = (bar.px / (g.cosLat * scaleOf(view))) * 111.195 * g.cosLat;
  near(km, bar.km, 1e-6);
});

test("the regional map frame and the point in polygon test", () => {
  const square = [[0, 0], [2, 0], [2, 2], [0, 2], [0, 0]], hole = [[0.5, 0.5], [1.5, 0.5], [1.5, 1.5], [0.5, 1.5], [0.5, 0.5]];
  const f = makeFrame([square]);
  assert.equal(f.originLon, 0); assert.equal(f.originLat, 2); assert.equal(f.cols, 40); assert.equal(f.rows, 40);
  assert.ok(inRings([square], 1, 1));
  assert.ok(!inRings([square], 3, 1));
  assert.ok(!inRings([square, hole], 1, 1), "a hole is outside");
  const v = makeView(f, 500, 500), a = toPixel(v, f, 0, 2), b = toPixel(v, f, 2, 0);
  assert.ok(a[0] >= 0 && a[1] >= 0 && b[0] <= 500 && b[1] <= 500);
});

test("the invented layers of the synthetic bundle load and follow their contract", () => {
  const d = JSON.parse(readFileSync(join(bundle, "cell_layers_XAA_solar.json"), "utf8"));
  const layers = {};
  for (const l of d.layers) layers[l.name] = parseLayer(buf(l.file));
  const g = makeGrid(d, parseIndex(buf(d.index_file)), layers);
  for (let i = 1; i < g.n; i++) assert.ok(g.index[i] > g.index[i - 1], "the index increases");
  assert.ok(g.index[g.n - 1] < g.rows * g.cols);
  const [lo, hi] = extent(g, "cf_median");
  assert.ok(lo > 0.05 && hi < 0.6);
  assert.equal(valueAt(g, "cf_m0", 3), null, "one cell is null on purpose");
  for (let i = 0; i < g.n; i++) { const a = valueAt(g, "cf_min", i), m = valueAt(g, "cf_median", i), b = valueAt(g, "cf_max", i); assert.ok(a <= m && m <= b); }
});

// ---- state in the URL -----------------------------------------------------------------------------------------------------------

test("an address restores the same state and the same address", () => {
  const { state, notices } = parseState("?tab=potential&tech=wind&ssp=ssp585&model=ukesm1-0-ll&land=permissive&fleet=F2&p.capex_usd_per_kw=900.5");
  assert.deepEqual(notices, []);
  assert.equal(state.tab, "potential"); assert.equal(state.params.capex_usd_per_kw, 900.5);
  const url = encodeState(state);
  assert.deepEqual(parseState(url).state, state);
  assert.equal(encodeState(parseState(url).state), url);
  assert.equal(encodeState({ ...DEFAULTS, params: {} }), "");
});

test("an invalid value returns to the default and is reported", () => {
  const { state, notices } = parseState("?tab=nope&tech=fusion&ssp=ssp999&land=x&p.capex=abc&p.ok=2&model=&fleet=F9");
  assert.deepEqual(new Set(notices), new Set(["tab", "tech", "ssp", "land", "p.capex", "model", "fleet"]));
  for (const k of ["tab", "tech", "ssp", "land", "model", "fleet"]) assert.equal(state[k], DEFAULTS[k]);
  assert.deepEqual(state.params, { ok: 2 });
});

test("a technology the country cannot evaluate is refused and the default follows the country", () => {
  const { state, notices } = parseState("?tech=solar", ["wind"]);
  assert.deepEqual(notices, ["tech"]);
  assert.equal(state.tech, "wind");
  assert.equal(parseState("", ["wind"]).state.tech, "wind");
  assert.equal(encodeState(parseState("", ["wind"]).state, ["wind"]), "");
  assert.equal(TABS.length, 7);
});

// ---- the built page -------------------------------------------------------------------------------------------------------------

function built() {
  const d = mkdtempSync(join(tmpdir(), "geofrea-country-"));
  for (const n of ["hugo.toml", "i18n", "layouts", "assets", "static", "content", "synthetic_bundle"]) cpSync(join(web, n), join(d, n), { recursive: true });
  cpSync(join(web, "synthetic_bundle"), join(d, "bundle"), { recursive: true });
  execFileSync("hugo", ["--minify", "--panicOnWarning", "--destination", join(d, "public")], { cwd: d, stdio: "pipe" });
  return d;
}

test("the country page carries its data, its script and the files of its layers, in both languages", () => {
  const d = built();
  try {
    for (const lang of ["en", "pt-br"]) {
      const html = readFileSync(join(d, "public", lang, "countries", "xaa", "index.html"), "utf8");
      assert.match(html, /id=country-app/);
      assert.match(html, /id=data-country/);
      assert.match(html, /js\/country\.mjs/);
      const data = JSON.parse(/id=data-country>(.*?)<\/script>/s.exec(html)[1]);
      assert.equal(data.iso3, "XAA");
      assert.ok(data.rings.length > 0);
      assert.ok(data.attribution.length > 0, "the attribution comes from the manifest");
      for (const k of ["tab_overview", "tab_data", "loading", "load_error", "zoom_in", "hover_hint"]) assert.ok(data.strings[k], `${lang} ${k}`);
    }
    for (const f of ["cell_layers_XAA_solar.json", "cell_index_XAA_solar.i32", "cell_cf_median_XAA_solar.f32"]) assert.ok(existsSync(join(d, "public", "bundle", f)), f);
    const en = JSON.parse(/id=data-country>(.*?)<\/script>/s.exec(readFileSync(join(d, "public", "en", "countries", "xaa", "index.html"), "utf8"))[1]);
    const pt = JSON.parse(/id=data-country>(.*?)<\/script>/s.exec(readFileSync(join(d, "public", "pt-br", "countries", "xaa", "index.html"), "utf8"))[1]);
    assert.notEqual(en.strings.tab_overview, pt.strings.tab_overview);
  } finally { rmSync(d, { recursive: true, force: true }); }
});

test("the layout works at 360 px and at 1440 px: fluid canvas, scrolling tabs, no fixed width above 360", () => {
  const css = readFileSync(join(web, "assets", "css", "site.css"), "utf8");
  assert.match(css, /\.map-stage canvas \{[^}]*width: 100%/);
  assert.match(css, /\.tabs \{[^}]*overflow-x: auto/);
  assert.match(css, /@media \(max-width: 40rem\)/);
  for (const m of css.matchAll(/(?<![a-z-])(?:min-)?width:\s*(\d+(?:\.\d+)?)px/g)) assert.ok(Number(m[1]) <= 360 || /max-width/.test(m[0]), `fixed width ${m[0]}`);
  // the map fits the canvas at both widths, the smaller with the taller ratio the script uses
  for (const [w, h] of [[336, 286], [1200, 720]]) {
    const g = grid(), v = makeView(g, w, h), a = toPixel(v, g, 10, 5), b = toPixel(v, g, 10.15, 4.8);
    assert.ok(a[0] >= 0 && a[1] >= 0 && b[0] <= w && b[1] <= h, `${w}x${h}`);
  }
});
