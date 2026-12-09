# M1: proposal of the H1 and H2 criteria (for Douglas's verdict)

Status: PROPOSAL. Nothing here is frozen. `config/fleet_risk.yaml` stays empty until the owner approves the values; no value is entered after a real result is seen. Every number below is justified only by the structure of the GEM fleet and by synthetic power analysis, never by `delta_dis` of a real run.

## Common definitions (fixed by the code, M-F7-14)

- `S_i = delta_dis_i - 1` per plant and combination (GHM x GCM x SSP). `L_i = P_i * max(0, -S_i)`: a dimensionless, capacity-weighted exposure. It is never converted into MW or MWh lost.
- A sign is robust when at least 2/3 of the combinations agree (U-09).
- Only plants with a reliable association enter the main result. In India the approximate coordinates are reported separately as complementary coverage, and the exact sample is never extrapolated to the whole fleet.

## H1: spatial heterogeneity with offsetting signs

- Formulation: at least one region has a robust negative and another a robust positive `S_region`, and the signal is organised by region, not scattered among plants.
- Main metric: cancellation index (gross vs net regional exposure) and regional coherence `R = sum_r |sum_{i in r} P_i S_i| / sum_i P_i |S_i|`, tested against a permutation null of `S` among plants of the same member.
- Parameters to approve: `min_region_plants`, `min_region_capacity_share`, `min_cancellation`, `alpha`, `n_perm`, `seed`.

| Parameter | Alternatives | Justification | Sensitivity / limitation |
|---|---|---|---|
| `min_region_plants` | 3, 5 | A regional mean of fewer than 3 plants is one plant. | Larger values drop small regions, mostly in PRT. |
| `min_region_capacity_share` | 0.05, 0.10 | Keeps a region that carries a real part of the fleet. | Capacity is concentrated (a few large plants), so the share, not the count, decides. |
| `min_cancellation` | 0.10, 0.20 | Below 0.10 the regional offset is within the range of ordinary heterogeneity. | Must be checked by synthetic power analysis before approval. |
| `alpha` | 0.05 | Convention; one-sided, with the +1 correction. | With `n_perm` = 999 the p floor is 0.001. |
| `n_perm`, `seed` | 999, fixed | Reproducibility; the seed belongs to the rule. | Cost grows linearly with combinations x plants. |

Sensitivity of the conclusion: reported for every alternative pair; H1 is declared robust only if the decision is the same in all of them.

## H2: concentration of the exposure

- Formulation: among plants with a robust negative sign, a small group carries most of the exposure, beyond what its capacity alone explains.
- Main metric: share of `L` carried by the top `f` of the plants, against the share of capacity carried by the top `f` of the plants by capacity (benchmark). A permutation of `S` cannot separate the two, so H2 is deterministic.
- Parameters to approve: `top_fraction`, `min_plants`, `min_top_share`, `min_excess_over_capacity`.

| Parameter | Alternatives | Justification | Sensitivity / limitation |
|---|---|---|---|
| `top_fraction` | 0.10, 0.20 | Conventional concentration shares. | Reported for both. |
| `min_plants` | 10, 20 | Below it a top fraction is one or two plants. | PRT may fall below it; then H2 is "not supported: too few plants", not "false". |
| `min_top_share` | 0.5, 0.6 | A majority of the exposure. | |
| `min_excess_over_capacity` | 0.10, 0.20 | Separates a concentrated fleet from concentrated exposure. | Gini of `L` and by region are reported as context, not as the criterion. |

## Limitations that bear on both

- Association coverage: only BRA has a calibrated per-country limit (1,202 m). PRT and IND lack 20 verified pairs per half. The approximate-coordinate radius cannot be calibrated (1 pair). The pooled limit is window-sensitive and dominated by India, whose false-pairing rate is about 17%.
- In India only about 27% of the capacity is reliably associated, so the H1/H2 result there describes that subset.
- 2/3 agreement over 45 combinations is not independent evidence: the combinations share GCMs and GHMs.

## Decisions requested from Douglas

1. Which alternative of each parameter above to pre-register (or other values with a primary source).
2. A synthetic power analysis (fleet structure only) to confirm `min_cancellation` and `min_excess_over_capacity` before freezing: yes or no.
3. Per-country association limits: accept BRA only, and keep PRT and IND blocked or reported as exploratory.
4. Whether to seek further independent sources for IND and PRT (APA, ANA, India-WRIS: licences not yet verified).
