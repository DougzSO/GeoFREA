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
