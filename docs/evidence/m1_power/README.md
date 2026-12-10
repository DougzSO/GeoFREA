# M1: design diagnostic of H1 and H2 (synthetic power analysis)

> Screening before DEC-117: the regions are the GEM `subnational_unit` labels. It was repeated with GADM level-1 regions in `docs/evidence/m1_screening_gadm/power/`; this directory is kept as it was.

> Classification (DEC-119): pre-DEC-117 development history (GEM regions); it does not validate any method quantitatively for the GADM partition. The Brazilian repetition with GADM is in `docs/evidence/m1_screening_gadm/power/`.

Design diagnostic, not evidence for H1 or H2. Data used: number of plants, capacity, subnational region and 0.5 degree cell of the 220 Brazilian hydro plants with exact coordinates (GEM canonical table); no `delta_dis`, no hydrology output. Rules: the ones registered in `config/fleet_risk.yaml` (approved 2026-12-09), never changed by the analysis. 45 combinations per replicate, member spread 0.03, 100 replicates per scenario, base seed 20261209 with one stream per (analysis, scenario, replicate). Scripts: `scripts/synthetic/m1_power_analysis.py` (`scenarios.csv`, `summary.json`) and `scripts/synthetic/m1_power_surrogate.py` (`surrogate_null.csv`, 40 replicates, 499 surrogates).

Structure: 220 plants, 110,140 MW, 165 cells (at most 6 plants per cell), 24 regions of which 5 meet the H1 eligibility (5 plants, 5% of capacity); the top 20% of the plants hold 76.8% of the capacity.

## H1

| Scenario | Criteria without the p-value | Criteria with the cell-permutation p-value | Alternatives disagree |
|---|---|---|---|
| null, independent cells | 0.87 | 0.00 | 0.31 |
| null, spatial field 300 km | 0.82 | 0.35 | 0.25 |
| null, spatial field 1000 km | 0.57 | 0.40 | 0.22 |
| null, global decline (one sign) | 0.00 | 0.00 | 0.00 |
| regional effect weak / moderate / strong | 1.00 / 1.00 / 1.00 | 0.91 / 1.00 / 1.00 | 0.01 / 0 / 0 |
| strong, 50% of the plants | 0.97 | 0.97 | 0.32 |
| strong, 25% of the plants | 0.68 | 0.68 | 0.66 |

Findings. (1) The criteria without the p-value do not discriminate: noise with no regional organisation meets them in 57% to 87% of the replicates. (2) The cell permutation is valid for independent cells (0.00) but not for a spatially autocorrelated field (0.35 and 0.40 against a nominal 0.05), so its p-value cannot be read as confirmatory. (3) The spatial surrogate null (`surrogate_null.csv`) rejects 0 of 40 in four null scenarios and 0.75, 1.00 and 1.00 in the weak, moderate and strong regional scenarios. (4) With 25% of the plants (about the Indian reliable coverage) the power is 0.68 and the verdict changes with the thresholds in 66% of the replicates. Cost: about 2 s per replicate at 220 plants (45 x 999 permutations).

Consequence: the approved configuration is kept, the p-value is reported as `descriptive_not_confirmatory`, and the choice of the null is OQ-128.

## H2

| Scenario | Supported | Alternatives disagree | Not evaluable |
|---|---|---|---|
| null, equal sensitivity (real capacities) | 0.00 | 0.00 | 0.00 |
| null, equal sensitivity, 25% of the plants | 0.00 | 0.00 | 0.00 |
| null, log-normal sensitivity (sd 1) | 0.04 | 0.94 | 0.00 |
| concentration weak / moderate / strong | 0.00 / 0.97 / 1.00 | 0.35 / 0.03 / 0.00 | 0 |
| strong, 25% of the plants | 0.73 | 0.35 | 0.00 |

Findings. The false-positive rate is at most 0.04, a fleet concentrated in capacity is not read as concentrated exposure (the benchmark works), the power is high for moderate and strong concentration and the weak one is not detected, by design. A broad unorganised distribution of exposure changes verdict with the thresholds in 94% of the replicates, so it would be reported as `threshold_sensitive`. The rule needs 20 robust-negative plants; the real number is unknown until a run exists.

Limits of the diagnostic: one country structure (Brazil), synthetic signals with a simple regional or hot-plant design, replicates of a single seed family; it says nothing about the real hydrology.
