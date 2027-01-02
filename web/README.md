# web/: GeoFREA platform site

Hugo site (no third-party theme) that reads a bundle as `data/`. This folder holds no real data: the bundle used in CI and in the preview is the synthetic one (`synthetic_bundle/`, invented countries).

Versions: `versions.json` (Hugo, Node, actions; the workflow `.github/workflows/web.yml` checks it).

## Run locally

Synthetic bundle:

```
cd web
npm run bundle:synthetic
hugo server
```

Real bundle (after V3-07; the bundle never enters Git): `npm run bundle:real -- <path-to-bundle>`, then `hugo server`.

## Checks

- `npm test`: i18n gate, clean build and valid links under `/` and `/GeoFREA/`, no template names a country.
- `npm run build`: i18n gate, then `hugo --minify --panicOnWarning`. A missing translation key fails here.
- `node scripts/check_links.mjs public /GeoFREA/`: internal links of the built site.

- `node scripts/check_preview.mjs public`: a preview has only HTML, CSS and XML, no marker of real data, a banner on every page.
- `node scripts/export_preview.mjs <empty-dir>`: writes the files of the separate preview repository (DEC-169), with the manual Pages workflow `preview/pages.yml`.

- `tests/worldmap.test.mjs`: classes of the bundle follow the rule of two thirds, the model and the drawn map agree with the bundle in the three selections, keyboard and search, accessible table.
- `tests/potential.test.mjs`: the Potential totals and ranges equal the table cells (synthetic bundle always, real bundle when present), every climate figure has its index entry, alt-text template and attribution.
- `tests/country-panels.test.mjs`: the Potential and Climate tabs are drawn in a fake DOM over the synthetic bundle; no error box, table rows equal the cells, selectors and alt text present.
- `tests/cost.test.mjs`: presets, address, refused values, fixed scales and the curve against the F6 curves (1% of the national total), reading at a cost; the Cost tab is drawn in `country-panels.test.mjs`.
- `tests/lcoe.test.mjs`: the LCOE kernel against the Python reference vectors (1e-9), presets S00, S15 and S16, limit cases, refusals, supply curve, an error in the degradation term caught, and the real bundle (ordered costs and the time).

The home map is drawn by `static/js/worldmap.mjs` from `static/js/worldmap-model.mjs` (pure, tested) with the bundle files `world_metric.json` and `boundaries.json`; the synthetic ones hold invented outlines.

Texts live in `i18n/en.yaml` and `i18n/pt-br.yaml`; colours, type and spacing in `assets/css/tokens.css`. Generated folders (`public/`, `resources/`, `bundle/`) are ignored by Git.
