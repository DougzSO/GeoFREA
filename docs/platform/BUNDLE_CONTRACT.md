# BUNDLE_CONTRACT.md: bundle of the public platform

Contract version 1.6.0. The bundle is the only input of the site (`web/`); the Python models are `src/geofrea_platform/contract.py`, the JSON Schema is `docs/platform/bundle.schema.json` (generated, a test keeps it in step), the validator is `python -m geofrea_platform.bundle validate <dir>`. Decisions that bind the content: D1, D2 (option B), D5, D6 and D8 (DEC-173).

## Files

| File | Model | Content |
|---|---|---|
| `registry.json` | `Registry` | Countries: ISO3, slug, names in `en` and `pt-br`, state (`available`, `in_preparation`), evaluable technologies (`solar`, `wind`). No template of the site names a country. |
| `world_metric.json` | `WorldMetric` | D1: `delta_e_relative`, scenario F0, ensemble rows, for the selections `solar_wind`, `solar`, `wind`. A row has the value, members found and expected, shares negative and positive, worst case, coverage share and the class. |
| `world_fleet.json` | `WorldFleet` | Fleet risk of the world map (V3 map views): per country and technology (`hydro`, `solar`, `wind`), the median of the indicator `s_country` over the members, the worst member (minimum), the number of members, the shares of negative and positive members and the class of rule U-09 over those signs. A technology that M1 does not evaluate is `not_evaluable` and keeps its reason (for example `no_registered_association_limit`). Derived by `geofrea_platform.world.fleet_rows` from `fleet_risk_country` and `fleet_risk_components`; the browser never recomputes a class. |
| `boundaries.json` | `Boundaries` | Simplified outlines (rings of longitude and latitude, closed) for the countries, Natural Earth, de facto lines (D5). |
| `parameters.json` | `Parameters` | Per country, the live controls: name, unit, nominal value, registered minimum and maximum, source, tier. The nominal value lies inside its range; no value outside the range is accepted (D6). |
| `cell_layers_<ISO>_<tech>.json` | `CellLayers` | Sparse layers of the candidate cells (central land scenario) on the 0.05 degree grid: origin, step, rows, columns, `n_cells`, index file (int32, `row*cols+col`, increasing), and per layer a float32 little-endian file with null `-9999`: `cf_m0`, `cf_median`, `cf_min`, `cf_max` (15 members), `n_members`, `dist_sub_km`, `degradation_low`, `degradation_high`. The degradation bounds are derived from the zone; the zone is not exported. |
| `supply_bins_<ISO>_<tech>.json` | `SupplyBins` | Capacity in bins (D2) per land scenario and member (`m0`, `median`): capacity-weighted CF and distance, degradation pair, capacity in MW. Bins split by energy share (0.1%) up to 10 levels; a bin never holds fewer than 2 cells. With these bins the reduced LCOE form gives a supply curve within 1% of the F6 curve. |
| `country_tables_<ISO>.json` | `CountryTables` | Per country, the tables of the tabs Overview, Fleet and gap, Potential and Expansion, copied from one source file of the official round each (source path and SHA-256 kept), with the states, reasons and nulls as they are. |
| `regions_<ISO>.json` | `RegionOutlines` | One entry per M2 region (GADM level 1): identifier, name, state (`matched`, `unmatched`, `ambiguous`, `shared`) and the rings of the Natural Earth admin 1 unit matched by an exact code. A region that is not `matched` has no rings: it stays in the tables, is named on the page and is not drawn. The validator requires the same regions as the table `supply_gap_regions`. |
| `limitations.json` | `Limitations` | The texts of the limitations each tab cites, read from `docs/LIMITATIONS.md`. |
| `manifest.json` | `Manifest` | Contract and bundle version, kind (`synthetic`, `real`), official round, methodology version, code commit, and for every other file its size, SHA-256, licence and attribution; the sources with licence and attribution. |

## Rules

- Every model refuses a field it does not name. Null is `null` in the file and `--` on the page.
- **Class of the world map.** `loss_all` when the share of negative members is one; `loss_most` when it is at least two thirds and below one; `gain_all` and `gain_most` likewise for the positive share; else `mixed`. Two thirds is rule U-09; nothing else is a threshold. A row not evaluable has the class `not_evaluable` and only null numbers. A share times the members found is a whole number.
- **D2 option B.** A cell layer may not be named `elevation_m`, `excluded_area_km2_E1` to `E6`, `dominant_exclusion`, `eligible_area_km2`, `pvcz_zone` or a slope: they reproduce WDPA, FABDEM or the PVCZ data cell by cell. Capacity appears only in bins. If the silhouette of the candidate cells is refused (OQ-144), the bundle becomes option C (regional tables and PNG only).
- **Size.** A file has at most 25 MiB and the bundle at most 80 MiB (DEC-185; the option B layers are about 15 MB and the climate layers about 30 MB).
- **Manifest.** Every file of the folder, except the manifest, is listed with its SHA-256. A real bundle names the official round, the methodology version and the code commit; a synthetic one names no round.
- **Links.** Every country of the metric is in the registry and is `available`; every country of the registry has an outline.
- The real bundle never enters Git, a Release, a workflow artifact or a log before the owner authorizes publication (D7, gate G2). The synthetic bundle (`web/synthetic_bundle/`) is the valid example of the tests.

## Exporter (V3-05)

`python -m geofrea_platform.export --data-dir <GEOFREA_DATA_DIR> --round <id> --out <folder>` writes registry, world metric, parameters, limitations, the tables of each country and the manifest. It reads the official round only, stops when the id, a product hash or a table hash differs, and refuses an output folder inside the repository or `outputs/`. The folder validates with `--partial` (no outlines yet). `scripts/platform/verify_export.py` compares every exported cell with its source and writes a report of counts only.

## Cell layers (V3-06) and the real bundle (V3-07)

The reduced LCOE form of the plan holds only while road cost and transmission loss are zero; the exporter stops otherwise. Per-member capacity-factor files are not exported (size); V3-12 decides them. `boundaries.json` comes from Natural Earth 50 m admin 0 (simplified 0.02 degrees, 2 decimals). `scripts/platform/trace_values.py` traces 15 values to the source and writes the size report.

## Tabs Overview and Fleet and gap (V3-11)

Contract 1.2.0 adds the table `supply_gap_members` (one row per member, scenario and selection: the dots of the page) and the column `sum_regional_deficits_mwh_yr` of `supply_gap_ensemble` (the sum of the regional deficits against the national deficit). `solar_wind` is a sum of energy and has no regional class or index in M2; the page does not colour its regions. Hydro is read from `fleet_risk_components` (state and reason) and, where evaluable, from the rows of `fleet_risk_country` (indicator S per member).

## Serving the bundle (V3-10)

The site reads the JSON files at build time (Hugo `data/`) and serves every file of the bundle under `bundle/`, where the country page loads the cell layers when a tab opens. A preview may carry the files of a synthetic bundle there (`check_preview.mjs` checks that the manifest says `synthetic` and names no round or commit); a real bundle is never served in a preview.

## Region correspondence

M2 regions are GADM level 1; the outlines are Natural Earth admin 1 (10 m, `scripts/data/acquire_platform_boundaries.py`). A region matches only by an exact code: the HASC code of GADM against `code_hasc` of Natural Earth, else ISO 3166-2. A name is never compared. The states are `matched`, `unmatched`, `ambiguous` (one code for two units) and `shared` (two M2 regions on one unit). Result of 2027-01-01: BRA 24 of 24, PRT 18 of 18, IND 29 of 31; the two unmatched are Dadra and Nagar Haveli and Daman and Diu, which Natural Earth holds as one unit; they wait for the owner's verdict. The table holds GADM names and identifiers, so it stays outside the repository (`scripts/platform/build_region_correspondence.py`).

## Interactive climate layers (contract 1.5.0)

`climate_layers_<ISO>.json` describes, on the 0.05 degree grid of the F4 forcing (all cells of the forcing, in the same layout as the
cell layers), 18 float32 layers: `change_<variable>_<ssp>` (ensemble mean over the models, window 2041-2070 against 1995-2014; percent
for radiation and wind, kelvin for temperature) and `agree_<variable>_<ssp>` (share of the models whose change has the sign of the
mean, from 0 to 1; the static figures dot the cells below `agreement_threshold`, two thirds). Files: `climate_cell_index_<ISO>.i32` and
`climate_<layer>_<ISO>.f32`. The validator checks sizes, index order and that every share lies in 0 to 1. The bundle limit is 80 MiB
(DEC-185). The window 2071-2100 stays only in the static figures.

## Climate figures and potential (contract 1.4.0)

`climate_figures_<ISO>.json` lists, per country, one figure for each variable (`solar` radiation, `wind`, `temperature`): the file
`climate_<ISO>_<variable>.webp`, its size, the SHA-256 of the F4 PNG it comes from, the agreement threshold (two thirds of the models
on the sign), the windows shown and the sensitivity window (2071-2100, OQ-118, DEC-106). The WebP is lossless: the pixels of the F4
PNG are unchanged. The validator refuses a missing file, a file that is not a WebP and an image without an entry in an index. The
Potential tab reads only the `potential_<technology>` tables (land scenario by member); the map layers are the central scenario.

## Views of the home map (contract 1.3.0)

Tabs above the world map change what it paints; the countries, the registry and the rule of the class do not change.
`Supply gap`: the class of `world_metric.json`. `Worst member`: `worst_case` of the same rows, on a diverging ramp scaled by the
largest loss and the largest gain among the countries shown (no threshold is invented; a country without a value is gray).
`Fleet risk`: the class of `world_fleet.json` for the technology chosen (hydro, solar or wind). The state is in the URL
(`?view=` and `?sel=`). The accessible table of the page follows the tab.

## Fixed parameters of the cost model (contract 1.6.0)

`parameters.json` also carries, per country, `fixed`: the two parameters of the reduced LCOE form that the visitor does not adjust, each by technology with
unit, value, source and tier: `opex_var_usd_per_mwh` (from the configuration of the country) and `reference_project_mw` (from its connection block). They come from
the row S00 of `lcoe_scenarios_<tech>__0p05.parquet`; the export stops if that row has an access road cost or a transmission loss other than zero, because the
reduced form is valid only then (L-054). With the eight adjustable parameters of `countries`, they are the whole input of the kernel in the browser (DEC-186, DEC-187).
