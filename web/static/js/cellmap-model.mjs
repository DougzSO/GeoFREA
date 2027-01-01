// Pure model of the cell map (V3-10): grid, view, projection, cell lookup, scale bar and colours. No DOM, so it runs in tests.
// Projection: plate carree scaled by the cosine of the central latitude of the grid, so a cell keeps its shape at the country's latitude.
export const KM_PER_DEGREE = 111.195;
export const MIN_ZOOM = 1;
export const MAX_ZOOM = 64;

export function parseIndex(buffer) {
  return new Int32Array(buffer);
}
export function parseLayer(buffer) {
  return new Float32Array(buffer);
}

// doc: a cell_layers_<ISO>_<tech>.json; index: Int32Array; layers: { name: Float32Array }
export function makeGrid(doc, index, layers) {
  if (index.length !== doc.n_cells) throw new Error(`index holds ${index.length} cells, ${doc.n_cells} expected`);
  for (const [name, values] of Object.entries(layers)) {
    if (values.length !== doc.n_cells) throw new Error(`layer ${name} holds ${values.length} values, ${doc.n_cells} expected`);
  }
  const step = doc.step_deg;
  const latMid = doc.origin_lat - (doc.rows * step) / 2;
  const nulls = {};
  for (const l of doc.layers) nulls[l.name] = l.null_value;
  return {
    rows: doc.rows, cols: doc.cols, step, originLon: doc.origin_lon, originLat: doc.origin_lat,
    n: doc.n_cells, index, layers, nulls, units: Object.fromEntries(doc.layers.map((l) => [l.name, l.unit])),
    latMid, cosLat: Math.cos((latMid * Math.PI) / 180),
  };
}

// View: centre in degrees, zoom >= 1, pixel size of the canvas. k = pixels per degree of latitude.
export function makeView(grid, width, height, fill = 0.94) {
  const k0 = Math.min(width / (grid.cols * grid.step * grid.cosLat), height / (grid.rows * grid.step)) * fill;
  return {
    width, height, k0, zoom: 1,
    cx: grid.originLon + (grid.cols * grid.step) / 2,
    cy: grid.originLat - (grid.rows * grid.step) / 2,
  };
}
export const scaleOf = (view) => view.k0 * view.zoom;

export function toPixel(view, grid, lon, lat) {
  const k = scaleOf(view);
  return [view.width / 2 + (lon - view.cx) * grid.cosLat * k, view.height / 2 + (view.cy - lat) * k];
}
export function fromPixel(view, grid, x, y) {
  const k = scaleOf(view);
  return [view.cx + (x - view.width / 2) / (grid.cosLat * k), view.cy - (y - view.height / 2) / k];
}
// Pixel rectangle of the cell (row 0 at the north edge, column 0 at the west edge).
export function cellRect(view, grid, row, col) {
  const west = grid.originLon + col * grid.step, north = grid.originLat - row * grid.step;
  const [x0, y0] = toPixel(view, grid, west, north);
  const [x1, y1] = toPixel(view, grid, west + grid.step, north - grid.step);
  return { x: x0, y: y0, w: x1 - x0, h: y1 - y0 };
}
// Position of a flat index in the sparse index (binary search), or -1 when the cell is not a candidate.
export function positionOf(grid, flat) {
  let lo = 0, hi = grid.n - 1;
  while (lo <= hi) {
    const mid = (lo + hi) >> 1, v = grid.index[mid];
    if (v === flat) return mid;
    if (v < flat) lo = mid + 1; else hi = mid - 1;
  }
  return -1;
}
// Cell under a pixel: { row, col, i } with i = -1 when the cell is inside the grid but not a candidate; null outside the grid.
export function cellAt(view, grid, x, y) {
  const [lon, lat] = fromPixel(view, grid, x, y);
  const col = Math.floor((lon - grid.originLon) / grid.step + 1e-9), row = Math.floor((grid.originLat - lat) / grid.step + 1e-9);
  if (row < 0 || col < 0 || row >= grid.rows || col >= grid.cols) return null;
  return { row, col, i: positionOf(grid, row * grid.cols + col) };
}
export function cellCentre(grid, row, col) {
  return [grid.originLon + (col + 0.5) * grid.step, grid.originLat - (row + 0.5) * grid.step];
}
// The value of a layer in a cell, or null when it is the null value of the layer (or not finite).
export function valueAt(grid, name, i) {
  if (i < 0) return null;
  const v = grid.layers[name][i], nul = grid.nulls[name];
  return !Number.isFinite(v) || (nul !== null && nul !== undefined && v === nul) ? null : v;
}
export function extent(grid, name) {
  let lo = Infinity, hi = -Infinity;
  for (let i = 0; i < grid.n; i++) {
    const v = valueAt(grid, name, i);
    if (v === null) continue;
    if (v < lo) lo = v;
    if (v > hi) hi = v;
  }
  return lo === Infinity ? null : [lo, hi];
}

// Zoom around a pixel: the point under the cursor stays under the cursor.
export function zoomAt(view, grid, x, y, factor) {
  const zoom = Math.min(MAX_ZOOM, Math.max(MIN_ZOOM, view.zoom * factor));
  if (zoom === view.zoom) return view;
  const [lon, lat] = fromPixel(view, grid, x, y);
  const next = { ...view, zoom };
  const k = scaleOf(next);
  next.cx = lon - (x - view.width / 2) / (grid.cosLat * k);
  next.cy = lat + (y - view.height / 2) / k;
  return clampView(next, grid);
}
export function panBy(view, grid, dx, dy) {
  const k = scaleOf(view);
  return clampView({ ...view, cx: view.cx - dx / (grid.cosLat * k), cy: view.cy + dy / k }, grid);
}
// The centre stays inside the grid, so the country cannot be lost off screen.
export function clampView(view, grid) {
  const west = grid.originLon, east = west + grid.cols * grid.step, north = grid.originLat, south = north - grid.rows * grid.step;
  return { ...view, cx: Math.min(east, Math.max(west, view.cx)), cy: Math.min(north, Math.max(south, view.cy)) };
}

// Scale bar: the round distance in km whose length is closest to `target` pixels, measured along a parallel at the central latitude.
const NICE_KM = [1, 2, 5, 10, 20, 50, 100, 200, 500, 1000, 2000, 5000];
export function scaleBar(view, grid, target = 100) {
  const kmPerPixel = KM_PER_DEGREE / scaleOf(view) / 1; // latitude degrees: the projection scales longitude by cos(lat) only
  let best = NICE_KM[0];
  for (const km of NICE_KM) if (Math.abs(km / kmPerPixel - target) < Math.abs(best / kmPerPixel - target)) best = km;
  return { km: best, px: best / kmPerPixel };
}

// Colours: a sequential ramp (light to dark) interpolated in sRGB between stops of "#rrggbb".
export function parseHex(h) {
  return [1, 3, 5].map((i) => parseInt(h.slice(i, i + 2), 16));
}
export function rampColour(stops, t) {
  const x = Math.min(1, Math.max(0, t)) * (stops.length - 1), i = Math.min(stops.length - 2, Math.floor(x)), f = x - i;
  const a = parseHex(stops[i]), b = parseHex(stops[i + 1]);
  return a.map((v, j) => Math.round(v + (b[j] - v) * f));
}
export function legendTicks(lo, hi, n = 5) {
  return Array.from({ length: n }, (_, i) => lo + ((hi - lo) * i) / (n - 1));
}
export function formatNumber(v, unit, decimals = 3) {
  if (v === null || v === undefined || Number.isNaN(v)) return "--";
  return `${v.toFixed(decimals)}${unit && unit !== "1" ? " " + unit : ""}`;
}
export function ringsToPixels(view, grid, rings) {
  return rings.map((ring) => ring.map(([lon, lat]) => toPixel(view, grid, lon, lat)));
}

// A frame for maps without cells (the regional map): the same view functions need the origin, size and central latitude only.
export function makeFrame(rings, step = 0.05) {
  let w = Infinity, e = -Infinity, s = Infinity, n = -Infinity;
  for (const ring of rings) for (const [lon, lat] of ring) { w = Math.min(w, lon); e = Math.max(e, lon); s = Math.min(s, lat); n = Math.max(n, lat); }
  const latMid = (n + s) / 2;
  return {
    step, originLon: w, originLat: n, cols: Math.max(1, Math.ceil((e - w) / step)), rows: Math.max(1, Math.ceil((n - s) / step)),
    latMid, cosLat: Math.cos((latMid * Math.PI) / 180), n: 0, index: new Int32Array(0), layers: {}, nulls: {}, units: {},
  };
}
// Point in polygon (even-odd) over every ring of a region.
export function inRings(rings, lon, lat) {
  let inside = false;
  for (const ring of rings) {
    for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) {
      const [xi, yi] = ring[i], [xj, yj] = ring[j];
      if (yi > lat !== yj > lat && lon < ((xj - xi) * (lat - yi)) / (yj - yi) + xi) inside = !inside;
    }
  }
  return inside;
}
