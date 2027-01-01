# GeoFREA platform: preview

Preview of the GeoFREA platform site (GeoFREA: Geospatial Fleet Risk, Expansion and Adaptation). It shows a skeleton with **synthetic data** (invented countries); no result of the GeoFREA thesis is published here. The code is under the Apache License 2.0 (`LICENSE`).

- Source of the site: Hugo, no third-party theme. Versions: `versions.json`.
- Run locally: `npm run bundle:synthetic`, then `hugo server`.
- Tests: `npm test`. Build: `npm run build`.
- Deploy: the workflow `pages.yml` runs only by hand (`workflow_dispatch`); it builds with the synthetic bundle, runs `scripts/check_preview.mjs` on the result and publishes to GitHub Pages.
