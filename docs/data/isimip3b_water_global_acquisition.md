# ISIMIP3b water acquisition through the global source files

Script: `scripts/data/acquire_isimip3b_water_global.py`. Code: `src/geofrea/climate_acquisition/global_source.py` (acquisition) and `progress.py` (monitor). Tests: `tests/unit/test_global_source.py`.

## Why

The plan of a water acquisition lists one output per (model, GCM, variable, country). The outputs of the three countries share one global source file, so the 90 outputs of the historical `2015soc` set come from 30 distinct global files (1850-2014, 14.77 GB). The server cut-out (`cutout_bbox`) creates one job per output, and the ISIMIP queue can hold a job for hours. The global source is therefore downloaded once and cut locally for each country.

## Method

1. The plan is the one `python -m geofrea.climate_acquisition plan --config <cfg>` writes. No second list of sources exists.
2. One process, one transfer at a time. A lock file (`logs/climate_acquisition/acquire_global.lock`, holding the PID) blocks a second instance; the lock of a dead process is taken over.
3. Each global file is fetched with `core.resumable_download.download_resumable` (`.part` file and HTTP Range) and checked against the SHA-512 of the ISIMIP catalogue before it is promoted.
4. Each country is cut with `download.crop_netcdf` (inclusive `sel` on the bounding box of the configuration), validated by `validate_requirement` and registered by `Downloader._register` (origin `isimip_server_global_crop`). The manifest contract is unchanged.
5. The global file is deleted once all its cuts are registered (`--keep-global` keeps it).
6. A heartbeat thread every 10 s, with no network call, writes `progress.json`, `progress.csv`, `events.jsonl`, `errors.log` and `summary.md` in `logs/climate_acquisition/global_<timestamp>/`. The bytes of a transfer in flight are the size of its `.part` file.

## Equivalence with the server cut-out

On h08 / gfdl-esm4 / ssp126 / dis for BRA, IND and PRT, the local cut and the server `cutout_bbox` file have identical dimensions, coordinates, values and attributes. The files are not byte-identical (different writers), so the comparison is on content.

## Commands

```
python scripts/data/acquire_isimip3b_water_global.py --config config/climate_acquisition_2015soc.yaml --plan
python scripts/data/acquire_isimip3b_water_global.py --config config/climate_acquisition_2015soc.yaml --run [--limit-sources N] [--countries BRA IND PRT] [--keep-global]
python scripts/data/acquire_isimip3b_water_global.py --config config/climate_acquisition_2015soc.yaml --verify
```

`--plan` is the default and neither touches the network nor writes. `--verify` re-hashes the registered outputs of the plan. A rerun skips every output that the manifest holds intact.

## Measured run (2026-12-07)

87 new outputs from 29 global files, 14.26 GB, 14,950 s (4.15 h) at 0.95 MB/s on average, 0 failures; 3 outputs were already intact. Evidence: `docs/evidence/2015soc_acquisition/report.md`.

## Value verification of the historical `dis` products (2026-12-08)

45 of 45 local products equal their global sources (337,421,700 values, 0 differences). Method, calendars and limits: `docs/evidence/2015soc_acquisition/value_verification.md`; script `scripts/data/verify_2015soc_values.py`. `qtot` was not verified by value. The 45 global reference files of the future `dis` products are listed by `scripts/data/inventory_future_dis_references.py` (read-only, no download) in `docs/evidence/2015soc_acquisition/future_dis_references.csv`; the future values are verified by `verify_2015soc_values.py --future` (`docs/evidence/2015soc_acquisition/future_value_verification.md`).
