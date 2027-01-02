// Pure model of the home map: one record per country for one selection. No DOM, so it runs in the browser and in tests.
export const CLASS_TOKEN = {
  loss_all: "--class-loss-all",
  loss_most: "--class-loss-most",
  mixed: "--class-mixed",
  gain_most: "--class-gain-most",
  gain_all: "--class-gain-all",
  not_evaluable: "--class-not-evaluable",
  in_preparation: "--class-in-preparation",
  no_data: "--class-no-data",
};
export const SELECTIONS = ["solar_wind", "solar", "wind"];

export function formatValue(v) {
  if (v === null || v === undefined || Number.isNaN(v)) return "--";
  const p = v * 100;
  return (p > 0 ? "+" : "") + p.toFixed(1) + "%";
}
export function formatShare(v) {
  return v === null || v === undefined ? "--" : Math.round(v * 100) + "%";
}
const fill = (tpl, vars) => tpl.replace(/\{(\w+)\}/g, (_, k) => (k in vars ? vars[k] : `{${k}}`));

export function buildModel(registry, boundaries, metric, selection, lang, strings) {
  if (!SELECTIONS.includes(selection)) throw new Error(`unknown selection ${selection}`);
  const byIso = new Map(registry.countries.map((c) => [c.iso3, c]));
  return boundaries.countries.map((b) => {
    const name = b.names[lang] ?? b.names.en;
    const reg = byIso.get(b.iso3);
    const rec = { iso3: b.iso3, name, rings: b.rings, href: null, value: null, cls: "no_data", members: null, coverage: null, worst: null };
    if (!reg) { rec.tooltip = `${name}. ${strings.tip_no_data}`; return rec; }
    rec.slug = reg.slug;
    if (reg.state === "in_preparation") { rec.cls = "in_preparation"; rec.tooltip = `${name}. ${strings.tip_in_preparation}`; return rec; }
    rec.href = reg.slug;
    const m = metric.countries[b.iso3]?.[selection];
    if (!m || m.status !== "value") { rec.cls = "not_evaluable"; rec.tooltip = `${name}. ${strings.tip_not_evaluable}`; return rec; }
    rec.cls = m.class;
    rec.value = m.value;
    rec.worst = m.worst_case;
    rec.coverage = m.coverage_share;
    rec.members = { found: m.n_members_found, expected: m.n_members_expected, negative: Math.round(m.share_negative * m.n_members_found), positive: Math.round(m.share_positive * m.n_members_found) };
    rec.tooltip = fill(strings.tip_value, {
      name, value: formatValue(m.value), found: m.n_members_found, negative: rec.members.negative, positive: rec.members.positive,
      worst: formatValue(m.worst_case), coverage: formatShare(m.coverage_share), cls: strings["class_" + m.class],
    });
    return rec;
  });
}

export function project([lon, lat]) {
  return [(lon + 180), (90 - lat)];
}
export function pathOf(rings) {
  return rings.map((r) => r.map((p, i) => (i ? "L" : "M") + project(p).map((x) => x.toFixed(2)).join(" ")).join("") + "Z").join("");
}

// ---- Views of the map (tabs above it): what the map paints changes, the countries and the rule of the class do not. ----
export const VIEWS = ["gap", "worst", "agreement", "coverage", "fleet"];
export const FLEET_SELECTIONS = ["hydro", "solar", "wind"];
export const VIEW_SELECTIONS = { gap: SELECTIONS, worst: SELECTIONS, agreement: SELECTIONS, coverage: SELECTIONS, fleet: FLEET_SELECTIONS };
export const RAMP_VIEWS = ["worst", "agreement", "coverage"];

// The selection kept when the view changes: the same technology if the new view has it, else the first one.
export function selectionFor(view, current) {
  const list = VIEW_SELECTIONS[view];
  if (!list) throw new Error(`unknown view ${view}`);
  return list.includes(current) ? current : list[0];
}

function base(b, reg, lang) {
  const name = b.names[lang] ?? b.names.en;
  const rec = { iso3: b.iso3, name, rings: b.rings, href: null, value: null, cls: "no_data", ramp: null, valueText: "" };
  if (reg) { rec.slug = reg.slug; if (reg.state === "available") rec.href = reg.slug; }
  return rec;
}

// One record per country for the view. `data` holds registry, boundaries, metric and fleet (world_fleet.json).
export function buildView(view, data, selection, lang, strings) {
  if (!VIEWS.includes(view)) throw new Error(`unknown view ${view}`);
  if (!VIEW_SELECTIONS[view].includes(selection)) throw new Error(`unknown selection ${selection} for ${view}`);
  if (view === "gap") {
    return buildModel(data.registry, data.boundaries, data.metric, selection, lang, strings).map((r) => ({ ...r, ramp: null, valueText: r.value === null ? "" : formatValue(r.value) }));
  }
  const byIso = new Map(data.registry.countries.map((c) => [c.iso3, c]));
  const records = data.boundaries.countries.map((b) => {
    const reg = byIso.get(b.iso3);
    const rec = base(b, reg, lang);
    if (!reg) { rec.tooltip = `${rec.name}. ${strings.tip_no_data}`; return rec; }
    if (reg.state === "in_preparation") { rec.cls = "in_preparation"; rec.tooltip = `${rec.name}. ${strings.tip_in_preparation}`; return rec; }
    const row = view === "fleet" ? data.fleet.countries[b.iso3]?.[selection] : data.metric.countries[b.iso3]?.[selection];
    if (!row || row.status !== "value") {
      rec.cls = "not_evaluable";
      rec.tooltip = `${rec.name}. ${row?.reason ? `${strings.tip_not_evaluable} (${row.reason})` : strings.tip_not_evaluable}`;
      return rec;
    }
    if (view === "worst") {
      rec.value = row.worst_case;
      rec.cls = "ramp";
      rec.valueText = formatValue(row.worst_case);
      rec.tooltip = fill(strings.tip_worst, { name: rec.name, worst: rec.valueText, value: formatValue(row.value), found: row.n_members_found });
    } else if (view === "agreement" || view === "coverage") {
      // A share between zero and one, painted on an absolute scale: the colour is the share.
      const share = view === "agreement" ? row.share_negative : row.coverage_share;
      rec.value = share;
      rec.cls = "ramp";
      rec.valueText = formatShare(share);
      rec.ramp = { token: view === "agreement" ? CLASS_TOKEN.loss_all : "--color-accent", pct: Math.round(share * 100), base: CLASS_TOKEN.mixed };
      rec.tooltip = fill(view === "agreement" ? strings.tip_agreement : strings.tip_coverage, {
        name: rec.name, value: rec.valueText, found: row.n_members_found, negative: Math.round(row.share_negative * row.n_members_found),
      });
    } else {
      rec.value = row.value;
      rec.cls = row.class;
      rec.valueText = formatSigned(row.value);
      rec.tooltip = fill(strings.tip_fleet, {
        name: rec.name, value: rec.valueText, cls: strings["class_" + row.class], found: row.n_members,
        negative: Math.round(row.share_negative * row.n_members), positive: Math.round(row.share_positive * row.n_members), worst: formatSigned(row.worst_case),
      });
    }
    return rec;
  });
  if (view === "worst") rampOf(records);
  return records;
}

export function formatSigned(v) {
  if (v === null || v === undefined || Number.isNaN(v)) return "--";
  return (v > 0 ? "+" : "") + v.toFixed(3);
}

// Diverging ramp of the worst case: negative values toward the strongest loss colour, positive toward the gain colour,
// each scaled by the largest absolute value of its sign among the countries shown. No threshold is invented.
export function rampOf(records) {
  const vals = records.filter((r) => r.cls === "ramp").map((r) => r.value);
  const min = Math.min(0, ...vals), max = Math.max(0, ...vals);
  for (const r of records) {
    if (r.cls !== "ramp") continue;
    const v = r.value;
    const t = v < 0 ? v / min : v > 0 ? v / max : 0;
    r.ramp = { token: v < 0 ? CLASS_TOKEN.loss_all : CLASS_TOKEN.gain_all, pct: Math.round(t * 100), base: CLASS_TOKEN.mixed };
  }
  return { min, max };
}
