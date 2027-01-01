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

Texts live in `i18n/en.yaml` and `i18n/pt-br.yaml`; colours, type and spacing in `assets/css/tokens.css`. Generated folders (`public/`, `resources/`, `bundle/`) are ignored by Git.
