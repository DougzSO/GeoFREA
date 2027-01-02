// Canvas views of the country page (V3-10): the cell map (one pixel per cell) and the regional map, with the same interface:
// wheel or buttons to zoom, drag or arrow keys to pan, value under the cursor, scale bar and legend with unit.
import {
  makeGrid, makeView, makeFrame, toPixel, cellRect, cellAt, zoomAt, panBy, scaleBar, valueAt, extent, rampColour, legendTicks, formatNumber,
  ringsToPixels, inRings, fromPixel, cellCentre, MAX_ZOOM, MIN_ZOOM,
} from "./cellmap-model.mjs";

const el = (tag, attrs = {}, text) => {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, v);
  if (text !== undefined) e.textContent = text;
  return e;
};
const css = (name, fallback) => getComputedStyle(document.documentElement).getPropertyValue(name).trim() || fallback;

class BaseMap {
  // options: { strings, rings (outline of the country), ramp (colour stops) }
  constructor(root, options) {
    this.root = root;
    this.o = options;
    this.s = options.strings;
    this.rings = options.rings ?? [];
    this.ramp = options.ramp ?? [1, 2, 3, 4, 5].map((i) => css(`--ramp-${i}`, "#888888"));
    this.canvas = el("canvas", { tabindex: "0", role: "img", "aria-label": this.s.map_label ?? "map" });
    this.readout = el("div", { class: "map-readout", "aria-live": "polite" });
    this.scale = el("div", { class: "map-scale" });
    this.legend = el("div", { class: "map-legend" });
    this.controls = el("div", { class: "map-controls" });
    for (const [label, fn, title] of [["+", () => this.zoom(1.6), this.s.zoom_in], ["\u2212", () => this.zoom(1 / 1.6), this.s.zoom_out], ["\u21ba", () => this.reset(), this.s.zoom_reset]]) {
      const b = el("button", { type: "button", title, "aria-label": title }, label);
      b.addEventListener("click", fn);
      this.controls.append(b);
    }
    const stage = el("div", { class: "map-stage" });
    stage.append(this.canvas, this.controls, this.readout);
    root.append(stage, this.legend, this.scale);
    this.bind();
    this.observer = new ResizeObserver(() => this.resize());
    this.observer.observe(stage);
    this.stage = stage;
  }
  bind() {
    const c = this.canvas;
    const pointers = new Map();
    let last = 0;
    c.addEventListener("wheel", (e) => { e.preventDefault(); const p = this.local(e); this.view = zoomAt(this.view, this.grid, p[0], p[1], e.deltaY < 0 ? 1.25 : 1 / 1.25); this.draw(); }, { passive: false });
    c.addEventListener("pointerdown", (e) => { c.setPointerCapture(e.pointerId); pointers.set(e.pointerId, this.local(e)); last = pointers.size === 2 ? this.pinch(pointers) : 0; });
    c.addEventListener("pointermove", (e) => {
      const p = this.local(e);
      if (pointers.has(e.pointerId)) {
        const before = pointers.get(e.pointerId);
        pointers.set(e.pointerId, p);
        if (pointers.size === 2) {
          const d = this.pinch(pointers);
          if (last) { const m = [...pointers.values()]; this.view = zoomAt(this.view, this.grid, (m[0][0] + m[1][0]) / 2, (m[0][1] + m[1][1]) / 2, d / last); }
          last = d;
        } else this.view = panBy(this.view, this.grid, p[0] - before[0], p[1] - before[1]);
        this.draw();
      } else this.hover(p);
    });
    const up = (e) => { pointers.delete(e.pointerId); last = 0; };
    c.addEventListener("pointerup", up); c.addEventListener("pointercancel", up);
    c.addEventListener("pointerleave", () => { if (!pointers.size) this.readout.textContent = this.s.hover_hint; });
    c.addEventListener("keydown", (e) => {
      const step = 40, keys = { ArrowLeft: [step, 0], ArrowRight: [-step, 0], ArrowUp: [0, step], ArrowDown: [0, -step] };
      if (keys[e.key]) { e.preventDefault(); this.view = panBy(this.view, this.grid, ...keys[e.key]); this.draw(); }
      else if (e.key === "+" || e.key === "=") this.zoom(1.6);
      else if (e.key === "-") this.zoom(1 / 1.6);
      else if (e.key === "0") this.reset();
    });
  }
  pinch(pointers) { const [a, b] = [...pointers.values()]; return Math.hypot(a[0] - b[0], a[1] - b[1]) || 1; }
  local(e) { const r = this.canvas.getBoundingClientRect(); return [e.clientX - r.left, e.clientY - r.top]; }
  zoom(f) { this.view = zoomAt(this.view, this.grid, this.view.width / 2, this.view.height / 2, f); this.draw(); }
  reset() { this.view = makeView(this.grid, this.view.width, this.view.height); this.draw(); }
  resize() {
    const w = Math.max(200, Math.round(this.stage.clientWidth)), h = Math.max(200, Math.round(w < 520 ? w * 0.85 : w * 0.6));
    const dpr = window.devicePixelRatio || 1;
    this.canvas.width = Math.round(w * dpr); this.canvas.height = Math.round(h * dpr);
    this.canvas.style.height = `${h}px`;
    this.dpr = dpr;
    const zoom = this.view?.zoom ?? 1, cx = this.view?.cx, cy = this.view?.cy;
    this.view = makeView(this.grid, w, h);
    if (cx !== undefined) { this.view.zoom = zoom; this.view.cx = cx; this.view.cy = cy; }
    this.draw();
  }
  drawOutline(ctx) {
    ctx.save();
    ctx.strokeStyle = css("--color-text", "#17212b"); ctx.lineWidth = 1.2; ctx.lineJoin = "round";
    for (const ring of ringsToPixels(this.view, this.grid, this.rings)) {
      ctx.beginPath();
      ring.forEach(([x, y], i) => (i ? ctx.lineTo(x, y) : ctx.moveTo(x, y)));
      ctx.closePath(); ctx.stroke();
    }
    ctx.restore();
  }
  drawScale() {
    const { km, px } = scaleBar(this.view, this.grid);
    this.scale.replaceChildren(el("span", { class: "scale-line", style: `width:${px.toFixed(0)}px` }), el("span", {}, `${km} km`));
  }
  setLegend(lo, hi, unit, label) {
    this.legend.replaceChildren();
    if (lo === null) { this.legend.append(el("span", { class: "legend-null" }, this.s.legend_no_values)); return; }
    const bar = el("span", { class: "legend-bar", style: `background:linear-gradient(90deg,${this.ramp.join(",")})` });
    const ticks = el("span", { class: "legend-ticks" });
    for (const t of legendTicks(lo, hi, 5)) ticks.append(el("span", {}, formatNumber(t, "", 3)));
    this.legend.append(el("strong", {}, `${label} (${unit && unit !== "1" ? unit : this.s.unit_fraction})`), bar, ticks);
  }
  destroy() { this.observer.disconnect(); this.root.replaceChildren(); }
}

export class CellMap extends BaseMap {
  // doc: cell_layers json; index: Int32Array; layers: { name: Float32Array }
  constructor(root, options, doc, index, layers) {
    super(root, options);
    this.grid = makeGrid(doc, index, layers);
    this.layer = options.layer;
    this.buffer = document.createElement("canvas");
    this.setLayer(this.layer);
    this.resize();
  }
  setLayer(name) {
    if (!(name in this.grid.layers)) throw new Error(`unknown layer ${name}`);
    this.layer = name;
    const g = this.grid, raw = extent(g, name), ext = raw && this.o.extentOf ? this.o.extentOf(name, raw) : raw;
    this.range = ext;
    this.buffer.width = g.cols; this.buffer.height = g.rows;
    const ctx = this.buffer.getContext("2d"), img = ctx.createImageData(g.cols, g.rows);
    if (ext) {
      const span = ext[1] - ext[0] || 1;
      for (let i = 0; i < g.n; i++) {
        const v = valueAt(g, name, i), p = g.index[i] * 4;
        if (v === null) { img.data.set([189, 189, 189, 255], p); continue; } // null cell: grey, not a value
        img.data.set([...rampColour(this.ramp.map((h) => h), (v - ext[0]) / span), 255], p);
      }
    }
    ctx.putImageData(img, 0, 0);
    this.setLegend(ext?.[0] ?? null, ext?.[1] ?? null, g.units[name], this.o.labelOf?.(name) ?? this.s[`layer_${name}`] ?? name);
    if (this.view) this.draw();
  }
  draw() {
    const ctx = this.canvas.getContext("2d"), g = this.grid;
    ctx.setTransform(this.dpr, 0, 0, this.dpr, 0, 0);
    ctx.fillStyle = css("--map-sea", "#ffffff"); ctx.fillRect(0, 0, this.view.width, this.view.height);
    const r = cellRect(this.view, g, 0, 0), k = this.view.k0 * this.view.zoom;
    ctx.imageSmoothingEnabled = false;
    ctx.drawImage(this.buffer, r.x, r.y, g.cols * g.step * g.cosLat * k, g.rows * g.step * k);
    this.drawOutline(ctx);
    this.drawScale();
  }
  hover(p) {
    const c = cellAt(this.view, this.grid, p[0], p[1]);
    if (!c) { this.readout.textContent = this.s.hover_hint; return; }
    const [lon, lat] = cellCentre(this.grid, c.row, c.col);
    const where = `${lat.toFixed(2)}, ${lon.toFixed(2)}`;
    if (c.i < 0) { this.readout.textContent = `${where}: ${this.s.cell_not_candidate}`; return; }
    const v = valueAt(this.grid, this.layer, c.i);
    this.readout.textContent = `${where}: ${v === null ? "--" : formatNumber(v, this.grid.units[this.layer])}${v === null ? " (" + this.s.state_null + ")" : ""}`;
  }
}

export class RegionMap extends BaseMap {
  // regions: [{ gid, name, rings, value (number or null), cls (favourable | adverse | indeterminate | null), text }].
  // options.mode "class" colours by class with a categorical legend; otherwise by value with the sequential ramp.
  constructor(root, options, regions) {
    super(root, options);
    this.regions = regions.filter((r) => r.rings.length);
    this.mode = options.mode ?? "value";
    this.grid = makeFrame(this.regions.length ? this.regions.flatMap((r) => r.rings) : this.rings.length ? this.rings : [[[0, 0], [1, 0], [1, 1], [0, 0]]]);
    this.unit = options.unit ?? "1";
    const vals = this.regions.map((r) => r.value).filter((v) => v !== null && v !== undefined);
    this.range = vals.length ? [Math.min(...vals), Math.max(...vals)] : null;
    if (this.mode === "class") this.classLegend(options.classNames, options.classTokens);
    else this.setLegend(this.range?.[0] ?? null, this.range?.[1] ?? null, this.unit, options.label ?? "");
    this.tokens = options.classTokens ?? {};
    this.resize();
  }
  classLegend(names, tokens) {
    this.legend.replaceChildren();
    const list = el("ul", { class: "legend-classes" });
    for (const key of [...Object.keys(tokens), null]) {
      const swatch = el("span", { class: "swatch", style: `background:${key ? css(tokens[key], "#888") : css("--map-no-value", "#bdbdbd")}` });
      const li = el("li"); li.append(swatch, document.createTextNode(key ? names[key] : names.none));
      list.append(li);
    }
    this.legend.append(list);
  }
  colour(r) {
    if (this.mode === "class") return r.cls ? css(this.tokens[r.cls], "#888") : css("--map-no-value", "#bdbdbd");
    if (r.value === null || r.value === undefined) return css("--map-no-value", "#bdbdbd");
    const span = this.range[1] - this.range[0] || 1;
    return `rgb(${rampColour(this.ramp, (r.value - this.range[0]) / span).join(",")})`;
  }
  draw() {
    const ctx = this.canvas.getContext("2d");
    ctx.setTransform(this.dpr, 0, 0, this.dpr, 0, 0);
    ctx.fillStyle = css("--map-sea", "#ffffff"); ctx.fillRect(0, 0, this.view.width, this.view.height);
    ctx.strokeStyle = css("--color-text", "#17212b"); ctx.lineWidth = 0.8;
    for (const r of this.regions) {
      ctx.fillStyle = this.colour(r);
      ctx.beginPath();
      for (const ring of ringsToPixels(this.view, this.grid, r.rings)) { ring.forEach(([x, y], i) => (i ? ctx.lineTo(x, y) : ctx.moveTo(x, y))); ctx.closePath(); }
      ctx.fill("evenodd"); ctx.stroke();
    }
    this.drawOutline(ctx);
    this.drawScale();
  }
  hover(p) {
    const [lon, lat] = fromPixel(this.view, this.grid, p[0], p[1]);
    const r = this.regions.find((x) => inRings(x.rings, lon, lat));
    if (!r) { this.readout.textContent = this.s.hover_hint; return; }
    const cls = r.cls ? this.o.classNames[r.cls] : this.o.classNames.none;
    this.readout.textContent = `${r.name}: ${cls}, ${r.text ?? "--"}`;
  }
}
export { MAX_ZOOM, MIN_ZOOM, toPixel };
