# Results synthesis, F1 to F4

DRAFT 2026-12-23. This file reports what the data-and-climate block produced and its state. It quotes no scientific result value: values are in F8 outputs and in `docs/evidence/`. Volumes below are measured from `outputs/DATASET_INDEX.json`. Run state is from `docs/STATUS.md`; scientific validation is not asserted.

## 1. State

F1, F1b, F2a, F2b, F3 and F4 are `conformant` in all phases and `ran_clean` in BRA, PRT and IND. F4 uses the ISIMIP3b chain of record; the CMIP6 chain of v1 is legacy (`--f4-version v1`). The official round is `20261216T023657Z-699973b1`.

## 2. Products and volumes per country

| Phase | Output folders | Files (BRA / PRT / IND) | BRA | PRT | IND |
|---|---|---|---|---|---|
| F1 | data_acquisition | 2 / 2 / 2 | 0.09 MB | 0.04 MB | 0.06 MB |
| F1b | data_quality_audit | 3 / 3 / 3 | 0.05 MB | 0.04 MB | 0.05 MB |
| F2a | grid_alignment | 125 / 125 / 133 | 2.78 GB | 0.04 GB | 1.11 GB |
| F2b | siting_layers | 28 / 28 / 28 | 1.01 GB | 0.01 GB | 0.39 GB |
| F3 | land_eligibility | 81 / 81 / 81 | 1.20 GB | 0.02 GB | 0.52 GB |
| F4 | climate_forcing, hazard_context, hydrology_forcing, climate_maps | 124 / 124 / 124 | 0.42 GB | 0.06 GB | 0.21 GB |

F4 file counts add climate_forcing (59), hazard_context (2), hydrology_forcing (1) and climate_maps (62).

## 3. What each phase delivers

- F1: registry of raw layers with provenance. 31 implementation decisions recorded in `docs/phases/F1_data_acquisition.md`.
- F1b: audit report; findings never block (M-F1b-02).
- F2a: all layers aligned to the 0.01 degree grid, plus `reference_grid` (CRS, transform, shape, mask hash).
- F2b: pixel layers per technology (exclusion, cost drivers, resource).
- F3: eligible area per 0.05 degree cell and the candidate table, the last raster stage (rasters become parquet).
- F4: change factors and relative runoff change per member `v2_<model>_<ensemble>_<ssp>_<start>_<end>`, reference `m0`; climate maps; 2071-2100 only for maps.

## 4. Caveats that travel with these results

- Gaps: six WorldCover BRA tiles and five GFDL-ESM4 cache blocks (see `02`).
- Source licences of some inputs were summarised by the owner, not read on the producers' pages (`THIRD_PARTY_NOTICES.md`).
- Limits and Tier 3 values: `docs/LIMITATIONS.md`.

## 5. First reading of F8: gross technical potential (RQ1, RQ-T)

Source: `outputs/thesis/T-R2_potential_<ISO3>_<tech>.csv` and `T-R2_land_interval_<ISO3>_<tech>.csv` (official round `20261216T023657Z-699973b1`, methodology 12.3.0, F8 `success` in BRA, PRT and IND on 2026-12-21). Values are annual energy E in TWh/yr, gross technical potential, at 0.05 degree, rounded to three significant figures. "Central" is the central land scenario at the reference member `m0`; "core range" is the minimum to maximum over the 15 core members (2041-2070) in the central scenario; "land interval" is restrictive to permissive land scenario at `m0`. Capacity does not vary with the member (it depends on land only).

| Country | Tech | Central E at m0 | Core range, central land | Land interval at m0 (restrictive to permissive) | Central capacity (GW) |
|---|---|---|---|---|---|
| BRA | solar | 26,700 | 26,200 to 27,500 | 6,790 to 76,200 | 16,500 |
| BRA | wind | 2,710 | 2,680 to 3,650 | 506 to 8,250 | 1,990 |
| IND | solar | 1,330 | 1,250 to 1,350 | 353 to 8,000 | 806 |
| IND | wind | 332 | 305 to 343 | 99.3 to 1,300 | 214 |
| PRT | solar | 247 | 246 to 256 | 51.7 to 906 | 153 |
| PRT | wind | 52.2 | 45.1 to 54.6 | 7.81 to 175 | 22.8 |

What the table shows, descriptively and without inference:

- The land scenarios move the potential by a factor of about 11 to 23 (permissive over restrictive), against a spread of a few per cent to about a third across climate members. This is the design of the scenarios (they are bounds, not draws), so the ratio describes this design, not a causal share (RQ-T limits, METHODOLOGY 1.1).
- Wind in BRA is the case where the climate range is widest and asymmetric: the member maximum is about 35 per cent above `m0`.
- The values are gross potential: no grid, demand, cost or acceptance filter applies. They do not validate the potential against external estimates; that is F7b and its limits (`docs/LIMITATIONS.md`).

Not yet read for this hub: T-R1 (density maps), T-R3 (member agreement), T-R9 (exclusion shares, enrichment, comparison with published estimates), T-M2 and T-M3 tables, and the F6 cost outputs. Add them here with their `T-<id>` and manifest when they are read.
