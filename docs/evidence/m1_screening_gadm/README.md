# H1 screening repeated with GADM level-1 regions (after DEC-117)

> Classification (DEC-119): post-DEC-117. The Brazilian power analysis is descriptive evidence (repeated with GADM, same parameters and seeds). The Arthur null of Portugal is partial (2 of 10 scenarios) and preliminary: no conclusive type I error is estimated and nothing is generalised to other countries or scenarios. The pilots that were not repeated stay pre-DEC-117 historical evidence (`m1_spatial_null/`). H2 is unchanged. Nothing here is used to compute a p-value or to decide H1; future spatial inference would need a full new screening.

The earlier screening (`docs/evidence/m1_power/`, `docs/evidence/m1_spatial_null/`) was run with the GEM `subnational_unit` as the region; it is kept unchanged and is labelled **pre-DEC-117**. This directory repeats the diagnostics that depend on the regional partition with the operational GADM 4.1 level-1 regions (`M1_REGION_SOURCE=gadm` in `scripts/synthetic/m1_power_analysis.py`, which calls `geofrea.fleet_risk.regions`). Same parameters, same seeds, same rules (`config/fleet_risk.yaml`); synthetic fields over the real fleet geometry; no `delta_dis`, no empirical M1 result, no p-value used for any decision.

Provenance. Run date 2026-12-09; code base commit `3c3a6e8` plus the working tree of Session 2 (not yet committed when run); config `config/fleet_risk.yaml` sha256 `db52fa9fd660499c78e418770687e83c978b1aeac2d49ba7952a5957d0650386`; `config/countries.yaml` sha256 `9240efa1b692b252285580401b275adf75d383488ce4a3a322fa75c764453839` (carries the GADM level-0 hashes); GADM files: `docs/evidence/m1_regions/gadm_provenance.json`. The seed is `20261209` (`summary.json`); the Arthur pilot uses its fixed stream (see its header).

## Dependence on the partition

The simulated regional effect, the regional coherence `R`, the cancellation index and the eligibility of a region are all functions of the region of each plant, so the screening is not independent of the partition. In Brazil the GEM partition had 24 regions with 5 eligible; GADM has 23 (one is the unassigned plant, `unknown`) with 7 eligible. The results changed in size, not in the conclusion:

| H1 scenario (Brazil, 100 replicates) | criteria met, GEM | criteria met, GADM | threshold-sensitive, GEM | threshold-sensitive, GADM |
|---|---|---|---|---|
| null, independent cells | 0.87 | 0.98 | 0.31 | 0.62 |
| null, spatial field 300 km | 0.82 | 0.93 | 0.25 | 0.52 |
| null, spatial field 1000 km | 0.57 | 0.64 | 0.22 | 0.37 |
| null, global decline | 0.00 | 0.00 | 0.00 | 0.00 |
| regional effect weak / moderate / strong | 1.00 | 1.00 | 0.01 / 0 / 0 | 0.09 / 0.01 / 0 |
| strong, 50% of plants | 0.97 | 0.97 | 0.32 | 0.79 |
| strong, 25% of plants | 0.68 | 0.69 | 0.66 | 0.74 |

The descriptive criteria of H1 do not discriminate: noise with no regional organisation meets them in 64% to 98% of the replicates (57% to 87% with GEM regions), and with more eligible regions a mixed-sign pattern is easier to produce by chance. H2 is unchanged (every rate equal to the GEM run: its statistics do not use the partition except through the Gini by region).

## Files

- `power/`: `scenarios.csv`, `summary.json` (structure, seeds, rules). Command: `M1_REGION_SOURCE=gadm python scripts/synthetic/m1_power_analysis.py BRA <dir> --reps 100`. The column `rate_supported_with_p_value` is the historical local p-value of the earlier design, kept only to compare with the GEM run; it is not used by the operational code.
- `arthur/`: Arthur fixed-Moran-I screening of Portugal on GADM regions, same parameters as the earlier run (queen weights, 50 replicates, B = 199, fixed stream); **partial**: two of the ten scenarios finished (`A_stationary_iso`, `B_anisotropic`; the file is a checkpoint and the script resumes from it). The run was stopped because it takes about 13 s per replicate (about 11 min per scenario in Portugal, more in Brazil and India) and it slowed the validation suite. Command: `M1_REGION_SOURCE=gadm python scripts/synthetic/m1_arthur_pilot.py PRT <dir> --reps 50 --level-reps 20 --b 199 --weights queen`.

| Portugal, Arthur null, rejections at 0.05 of 50 | GEM regions (2 regions) | GADM regions (12 regions) |
|---|---|---|
| A_stationary_iso | 1 (0.02) | 8 (0.16; 95% interval 0.07 to 0.29) |
| B_anisotropic | 1 (0.02) | 3 (0.06; 95% interval 0.01 to 0.17) |

With the GEM label Portugal had two regions and the coherence statistic was nearly degenerate, so the earlier Portuguese type I rates were not informative; with the operational partition the first scenario rejects 16%, which is above the nominal level in that scenario only; this is preliminary (50 replicates, 2 of 10 scenarios). Two scenarios do not show that the null is valid or invalid in Portugal; they show that the earlier Portuguese rows depended on the partition.

## Not repeated

The development and validation pilots of the spatial null (`m1_spatial_null/null_dev_BRA.csv`, `alt_dev_BRA.csv`, `null_val_BRA.csv`: 200 to 300 replicates, B = 499, several methods), the Arthur pilot for Brazil and India and the Arthur k-nearest sensitivity were not repeated: they need several hours each. Their region structures are the GEM ones (Brazil 24 regions, India 28, against 23 and 26 with GADM; Brazil moves from 5 to 7 eligible regions, India stays at 6), so their tables are **pre-DEC-117 screening** and are cited as such. The commands to repeat them are those of the headers of `scripts/synthetic/m1_spatial_null_pilot.py` and `m1_arthur_pilot.py` with `M1_REGION_SOURCE=gadm`. This is recorded as a limitation (L-274) and does not change the conclusion that no screened null was validated on the sparse fleet geometry.
