# Data and platform architecture

DRAFT 2026-12-23. Summary of the data banks after the Dec 2026 restructuring. Detail and measured schemas: `GeoFREA_data/DATA_ARCHITECTURE.md`. Catalog: `database/CATALOG.md`.

## 1. Banks and roles

| Bank | Role | Read by |
|---|---|---|
| `GeoFREA_data` | Focused bank of GeoFREA: `raw/`, `external/`, `interim/`, `outputs/`. Prepared for the v3 platform. | GeoFREA via `GEOFREA_DATA_DIR` |
| `database` | Central warehouse of what GeoFREA_data does not hold, plus provenance of the 2026-10 archive. | BRICS (`GFB_RAW_ROOT` = `database\raw`), catalog |
| `GeoFREA-BRICS_data` | Data of the BRICS re-submission; official run `data_g32r_20261207`. | GeoFREA-BRICS |
| CRAEI family | `CRAEI_*` stores kept apart; consolidation planned in Phase 4. | CRAEI |

Folder names under `GeoFREA_data` are consumed by code, `countries.yaml`, fetchers and manifests, so they are not renamed.

## 2. Catalog sizes (2026-12-23)

| Store | Units | Files | Size |
|---|---|---|---|
| database | 47 | 2209 | 80.3 GB |
| GeoFREA_data raw | 57 | 3852 | 190.2 GB |
| GeoFREA_data external | 15 | 1411 | 27.2 GB |
| GeoFREA-BRICS_data | 41 | 4222 | 45.9 GB |
| CRAEI family | 18 | 1031 | 390.1 GB |

## 3. Outputs layout for the platform

`outputs/<ISO3>/<phase>/{artifacts,data}`; `artifacts` and `data` may hold the same file by design. `outputs/DATASET_INDEX.json` lists every file with path, bytes, SHA-256 and measured metadata (rebuilt 2027-01-01, 1,901 files: BRA 546, IND 552, PRT 558, plus 245 in thesis, official, comparison and the manifests; the 2026-12-23 version listed 2,235 files and 334 of them no longer exist on disk). `outputs/references/` is frozen.

## 4. Conventions measured on the GeoTIFFs

All rasters are EPSG:4326. Combinations found: 0.01 degree float32 with nodata -9999 (276 files); 0.05 degree float32 -9999 (90); 0.01 degree uint8 255 (44); 0.01 degree uint16 65535 (18); 0.05 degree uint8 255 (12); 0.1 degree uint8 255 (6); 0.1 degree float32 -9999 (6). Tables are parquet; schemas by phase are in section 5 of `DATA_ARCHITECTURE.md`.

## 5. Platform notes (v3)

- Serve from `DATASET_INDEX.json`; verify with its SHA-256 before exposing a file.
- Do not depend on `database`: GeoFREA does not read it.
- Known gaps: six zero-byte WorldCover BRA tiles removed (S36W060, W063, W066, W069, W072, W075; re-download pending) and five GFDL-ESM4 blocks missing in the CRAEI cache.
- ESA WorldCover on IND (10 m) and `land_cover/IND` (about 100 m) share file names and are not redundant.

## 6. Cleanup trail

Removed duplicates are in `_QUARANTINE_VACATION_2026` with `QUARANTINE_MANIFEST.json` (origin, destination, size, SHA-256, reason). Deletion awaits the owner. The 2026-10 archive of GeoFREA_data lives in `database/_provenance/geofrea_2026-10/`.
