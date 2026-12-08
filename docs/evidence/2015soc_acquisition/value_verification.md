# Value verification of the historical 2015soc `dis` products

Run on 2026-12-08 with `scripts/data/verify_2015soc_values.py --run` (single process, one transfer at a time). It closes the numerical-equivalence gap of the 90 historical products of the global-source acquisition (`report.md`, OQ-125, DEC-111).

## Scope

- Variable `dis` only; scenario `historical`, `2015soc`, 1850-2014 (1,980 monthly steps), native 0.5 degrees.
- 3 hydrological models (h08, miroc-integ-land, watergap2-2e; CWatM excluded by L-270) x 5 GCMs (gfdl-esm4, ipsl-cm6a-lr, mpi-esm1-2-hr, mri-esm2-0, ukesm1-0-ll) x 3 countries (BRA, PRT, IND) = 45 local products, cut from 15 global files (7.44 GB downloaded again into `GEOFREA_DATA_DIR/_verification/2015soc_dis/`, never into `raw/`).
- The 45 products of `qtot` were not downloaded and are not covered by this verification; `qtot` rests only on the evidence of `report.md`.

## Method

Each global file was checked against its catalogue sha512, then compared with its three local products: dimension order, dtype, `units`, fill-value attributes, raw time numbers, CF epoch and calendar, coordinates (exact and ordered subset of the global grid), and every value of the decoded array in 120-month chunks (NaN positions included). A cut only selects cells, so equality must be exact. Each global file was deleted after a clean comparison; a divergence would have stopped the run and kept the file.

## Result

45 of 45 `EQUAL`. 337,421,700 values compared, 0 differ, maximum absolute difference 0.0. The sha256 of each local product equals the manifest entry (0 differences). The staging folder was empty at the end.

## Calendars

The time numbers are compared raw. The unit text is compared as a CF epoch (`1601-1-1 00:00:00` and `1601-01-01` are the same epoch; another epoch or unit is a divergence), and the calendar attribute must be equal. The mixed calendars of the models (proleptic_gregorian, 365_day, standard) are therefore preserved and checked, not converted.

## History

The first run flagged 3 products as DIVERGENT only because of the textual form of the time units (raw time numbers were equal). The comparison was changed to the semantic epoch and the run was repeated in full; the first report is kept in `GEOFREA_DATA_DIR/logs/climate_acquisition/value_verification_20261208T100153/` (not in the repository).

## Report

`value_verification_report.csv` (one row per product: models, GCM, country, global file, catalogue sha512, global sha256, local sha256, manifest sha256, counts, result). Report sha256: `4400aaf7b6527d692284b06e51e1af050fb457679516e8b4a9968caceb073401`.

Global sha256 (first 12 hex) per source: h08: 9e086abdf9bb, e265b7350a66, dbc7342e8129, 9b62170d4754, 0ca1dcf2d21b; miroc-integ-land: e2d5aac4c245, 8ec46597f690, bc220c586969, 5f0b9fdbda6e, 1396e5f5a6da; watergap2-2e: 10dba9b3bda0, 1f2fb980d903, 3d991732b77b, b3ab6907b694, 3f8be6e3873e (GCM order as above). Full hashes are in the CSV.

## Remaining limits

`qtot` not verified by value; the 180 future files were not compared here (their equivalence rests on the earlier ssp126 proof and the manifest hashes).
