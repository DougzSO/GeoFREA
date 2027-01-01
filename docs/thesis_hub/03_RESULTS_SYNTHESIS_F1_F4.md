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

Not yet read for this hub: T-R1 (density maps), T-R3 (member agreement), T-R9 (exclusion shares, enrichment, comparison with published estimates), and the F6 cost outputs. Add them here with their `T-<id>` and manifest when they are read.

## 6. T-M2 and T-M3: method inputs, not module results

Read 2027-01-01 from `outputs/thesis` (official round `20261216T023657Z-699973b1`). Despite their prefix, these tables do not hold the results of the modules M2 (supply gap) and M3 (adaptive expansion). They document the inputs of the potential and cost chain and the climate members. The module results are in the output folders `supply_gap`, `adaptive_expansion`, `fleet_risk` and `climate_evaluation`, and are not read here yet.

| Table | Files | What it holds |
|---|---|---|
| `T-M2_methods_<ISO3>_<tech>` | 6 (csv, tex, provenance), BRA, IND and PRT, solar and wind | Method inputs by category: exclusion rules, resource model, exclusion constraints, cost drivers and parameters, each with nominal, low and high value, unit, source, evidence tier and status. |
| `T-M3_members_<ISO3>` | 3 | The 16 climate members: reference `m0` plus 5 GCMs x 3 SSPs (2041-2070); `tcr_exception` is `False` for all. The three files are byte-identical. |
| `T-M3_uncertain_parameters_<ISO3>_<tech>` | 6 | The 11 cost parameters with range, distribution and tiers of range and nominal. The deterministic cost scenarios S00 to S16 of F6 vary eight of these parameters between the limits of their ranges (M-F6-13, U-03); they are not draws. |

Measured contents (counts of rows, not scientific results):

| Table | Solar | Wind |
|---|---|---|
| T-M2 rows per country | 30 (7 exclusion, 2 resource model, 6 constraints, 2 cost drivers, 13 parameters) | 42 (8, 10, 6, 2, 16) |
| T-M2 parameter tiers, BRA and IND | tier 1: 2, tier 2: 9, tier 3: 2 | tier 1: 3, tier 2: 9, tier 3: 4 |
| T-M2 parameter tiers, PRT | tier 2: 11, tier 3: 2 | tier 2: 12, tier 3: 4 |
| T-M3 range tiers, BRA | 1 / 6 / 3 (tiers 1 / 2 / 3; 1 row without tier) | 1 / 4 / 5 (1 row without tier) |
| T-M3 range tiers, IND | 1 / 5 / 4 | 1 / 3 / 6 |
| T-M3 range tiers, PRT | 0 / 7 / 3 | 0 / 6 / 4 |

What the tables show, descriptively:

- Structure is the same across countries (same rows per technology); values and sources differ by country (for example the capex and discount rate of the BRA wind table come from IRENA 2024 regional values). PRT has no tier 1 parameter or range.
- Tier 3 (author judgment or no source) is present in every table: 2 to 4 of the 13 or 16 parameters of T-M2 and 3 to 6 of the 11 ranges of T-M3. Each Tier 3 value belongs in `docs/LIMITATIONS.md`.
- In wind, `elevation_max_m` has a central value of 3,000 m with no source cited in the table, and one T-M2 wind row has status `verify`; both are already registered (L-210, L-025 in `docs/LIMITATIONS.md`). The other Tier 3 values were not checked one by one against `docs/LIMITATIONS.md`.
- In the BRA solar and wind tables, some rows carry ranges whose `low` and `high` are not ordered as names suggest (for example `river_width_exponent`: low 0.52, high 0.48); the columns follow the `bound_kind` of the row, so read that column before quoting a bound.

Module results of M1 (fleet risk), M2, M3 and F7 (H1 to H5) stay to be read from their output folders. H2 to H5 have no empirical text yet in `docs/thesis/hypotheses/`.

## 7. First reading of the module results (M1, M2, F7, M3)

Read 2027-01-01 from `outputs/<ISO3>/{fleet_risk,supply_gap,climate_evaluation,adaptive_expansion}/data` (official round `20261216T023657Z-699973b1`). Descriptive only: H1 is exploratory and H3 to H5 carry no verdict (M-F7-16); scientific validation is not asserted. Energy change is the relative change of the modelled annual energy of the fleet against the reference member `m0`, 2041-2070, over the 15 core members. Fleet energy is modelled reference energy, not metered generation.

### 7.1 M2: change of fleet energy (`supply_gap_members`, `supply_gap_country`)

| Country | Tech | Fleet in F0 | E ref (TWh/yr) | Relative change, min to median to max (F0) | Members negative | Robust sign |
|---|---|---|---|---|---|---|
| BRA | solar | 601 units, 19.8 GW | 33.8 | -2.0% to +0.4% to +2.5% | 5 of 15 | +1 |
| BRA | wind | 1,129 units, 35.6 GW | 141.7 | -3.7% to +2.7% to +8.2% | 3 of 15 | +1 |
| IND | solar | 3,291 units, 52.8 GW | 86.3 | -6.3% to -2.7% to +1.9% | 11 of 15 | -1 |
| IND | wind | 58 units, 3.7 GW | 8.6 | -6.8% to -0.8% to +4.2% | 10 of 15 | -1 |
| PRT | solar | 164 units, 3.4 GW | 5.6 | -0.6% to +1.9% to +3.3% | 1 of 15 | +1 |
| PRT | wind | 359 units, 5.7 GW | 18.2 | -8.6% to -2.9% to +3.9% | 12 of 15 | -1 |

- Only IND (solar and wind) and PRT wind have a negative median and a negative robust sign; their national deficit is above zero (IND solar 2.34 TWh/yr, IND wind 0.07, PRT wind 0.52 in F0). BRA and PRT solar have no national deficit in F0 and F3, BRA wind none either.
- The nested planned scenarios F0 to F3 change the fleet, not the direction: BRA solar goes from 601 units (F0) to 3,335 (F2, F3) and 19.8 to 140.3 GW, yet the median change stays between +0.2% and +0.4%; BRA solar F3 has robust sign 0 (7 of 15 members negative) while F0 has +1.
- The member spread is larger than the median in every row: the sign of a country-technology pair is carried by member agreement, not by the size of the median.

### 7.2 M1: fleet risk by component (`fleet_risk_country`, `f7_hypothesis_states`)

- `s_country` (capacity-weighted change, all combinations): BRA hydro -0.241 to +0.113 (median -0.044; 162 plants, 78.4 GW), BRA solar -0.020 to +0.025, BRA wind -0.041 to +0.086, IND solar -0.063 to +0.019, IND wind -0.073 to +0.043, PRT solar -0.005 to +0.033, PRT wind -0.088 to +0.040.
- Hydro is evaluable in BRA only; IND and PRT hydro are `not_evaluable` with reason `no_registered_association_limit` (L-313, DEC-160). In BRA hydro `prevalence_robust_negative` is 0.543.
- The decisions of H1 and H2 recorded by F7 are `not_supported` for every evaluable component (BRA hydro, solar and wind; IND solar and wind; PRT solar and wind), except the H2 of PRT solar, recorded `not_evaluable`. H1 is exploratory and this is not an inference about the fleet: see the screening limits in `docs/thesis/hypotheses/H1_results_discussion.tex`.

### 7.3 M3: adaptive expansion (`m3_h4`, `m3_h5`)

Counts of rows only (no interpretation of the values yet). `m3_h4`: 1,200 rows per country; status `comparable` BRA 390, IND 328, PRT 860; `uncoverable` 250, 712, 180; `zero_gap` 560, 160, 160. By rule (three countries): B0 1,168 comparable and 192 uncoverable; rule I 410 comparable and 950 uncoverable. `m3_h5`: status `evaluated` 657, 792, 844 and `no_selection` 424, 288, 236; IND and PRT have one `not_evaluable` row each. The high share of `uncoverable` under rule I and in IND is the first thing to explain before citing any H4 value (fleet coverage by candidate cells, L-314).

Not yet read: the values of `m3_h4` (effects of potential and cost), `m3_rho`, `m3_supply_curve`, `m3_transfers`, `f7_ensemble`, and T-R3, T-R9, T-O3.
