# M1 fleet_risk

Methodology items: M-M1-01 to M-M1-07, M-F7-14, U-09, V-06, L-270 to L-273

## Contract

Phase `fleet_risk` (`src/geofrea/fleet_risk/`, `preregistered=True`, configuration `config/fleet_risk.yaml`, empty until approval). Inputs: the canonical GEM table (`raw/gem_canonical/`), `hydrology_forcing` (`delta_dis`), HydroRIVERS and HydroBASINS, the F4 and F5 capacity-factor change for solar and wind. No reference generation and no MWh per plant.

## Conformance

| Item | Requirement | Implementation (module:function) | Test | Status |
|---|---|---|---|---|
| M-M1-01, OQ-120 | Canonical GEM table of hydro, solar and wind, all statuses, hydro typology kept, binational units kept, no `has_storage`, licence per record by `Other IDs (unit/phase)` (TZ ID: CC-BY-NC-4.0), unknown stays `unassigned`, atomic build, manifest with sha256 | `scripts/data/build_gem_canonical.py` | `test_build_gem_canonical.py` (18 tests incl. the real xlsx reader and the crosswalk) | built; separation materially shown on the real workbook (2,586 NC, 13,573 BY, 0 unassigned; hydro all CC BY); OQ-120 closure awaits the documentation and Douglas's acceptance |
| M-M1-02, M-M1-03 | `S_i = delta_dis_i - 1`; `L_i = P_i max(0, -S_i)`; `S_region = sum(P_i S_i) / sum(P_i)`; a negative ratio raises; undefined S leaves the denominator | `fleet_risk/hydro_metrics.py` | `test_fleet_risk_kernels.py` | pass (synthetic) |
| M-F7-14, U-09 | 2/3 sign agreement over the combinations; cancellation index (H1); Gini and top share with no default fraction (H2) | `fleet_risk/hydro_metrics.py` | `test_fleet_risk_kernels.py` | pass (synthetic); H1 (regional coherence against a permutation null) and H2 (top share against the capacity benchmark) in `fleet_risk/hypotheses.py`, rules passed in, no default; thresholds proposed in `docs/evidence/m1_association/h1_h2_proposal.md`, not frozen |
| M-M1-06 | Classes `reliable`, `approximate`, `unassociated`; limit per country (BRA 1,202 m, verified with GDW); fewer than 20 verified pairs per half: no limit; approximate coordinates are never reliable | `fleet_risk/association.py`, `scripts/data/validate_association.py` | `test_fleet_risk_kernels.py`, `test_fleet_risk_pipeline.py` | pass (synthetic); BRA operational, PRT and IND exploratory (L-272, OQ-129) |
| M-M1-07 | Coverage by count and capacity for every class and country, empty classes shown; basin-level interval of exposure | `fleet_risk/association.py:coverage`, `hydro_metrics.py:exposure_interval` | `test_fleet_risk_kernels.py` | pass (synthetic) |
| V-06 | The GEM tables never reach another phase | existing guard | the GEM isolation tests of F7b | unchanged |

## Active implementation decisions

- **D-M1-001 — Option A (2026-12-08, DEC-113, OQ-119).** Proportional sensitivity, no cap or damping, no run-of-river or reservoir function; plants are reported by type. The indicator is a hydrological sensitivity and an exposure by capacity, never MW or MWh lost.
- **D-M1-002 — Association (2026-12-08, DEC-113).** Read-only diagnostics on the real GEM table (nothing written): 665 hydro units in scope in BRA, IND and PRT; exact-coordinate nearest-reach distance P50 165 m, P90 718 m, P95 1,069 m, P99 2,467 m (pooled, 531 units); P95 by country BRA 827 m, IND 1,705 m, PRT 525 m. Capacity with exact coordinates: BRA 99.9%, PRT 85.5%, IND 37%. The pooled P95 is the provisional limit; a per-country limit is not used because the Indian scatter would widen the limit of the other countries. HydroBASINS and an independent verification set are not acquired (L-272).
- **D-M1-003 — Generation per country (2026-12-08).** ONS (BRA), CEA (IND) and DGEG/REN (PRT) are complementary context or external validation; M1 does not need them, and no individual generation is built from them.
- **D-M1-004 — Phase built, no real run (2026-12-09).** `fleet_risk` loads the canonical GEM table, associates plants to HydroRIVERS and HydroBASINS level 12, aggregates by region and writes the Parquet contract. A country without a registered limit in `fleet_risk.yaml` is refused. Independent verification with GDW v1 delta barriers (`docs/evidence/m1_association/`): only BRA has a calibrated per-country limit (1,202 m, stable for windows of 5 to 25 km); PRT and IND have fewer than 20 pairs per half; the approximate-coordinate radius cannot be calibrated (1 pair); the pooled P95 of D-M1-002 is window-sensitive and is superseded. H1 and H2 thresholds await Douglas (OQ-124).
- **D-M1-005 — H1 and H2 (2026-12-09, DEC-114, M-F7-14).** Approved parameters in `config/fleet_risk.yaml` (registered, frozen by `prereg-v2`). H2: top `ceil(0.20 N)` plants by `L_i` among robust-negative reliable plants, benchmark the capacity share of the same plants, `not_evaluable` below 20 plants or with no exposure. H1: cancellation index and regional coherence `R`, permutation by hydrological cell; the p-value is `descriptive_not_confirmatory` because the null is invalid under spatial autocorrelation (OQ-128). Sensitivity grids give `threshold_sensitive`. Synthetic power analysis in `docs/evidence/m1_power/`.
- **D-M1-006 — Units (2026-12-09).** `L_i` is MW of capacity-equivalent exposure, not dimensionless and not generation lost; `l_i = w_i max(0, -S_i)` is dimensionless (`hydro_metrics.normalized_exposure`). Contract columns `exposure_capacity_mw`, `exposure_low_capacity_mw`, `exposure_high_capacity_mw`.
- **D-M1-007 — Association per country (2026-12-09).** Brazil: 1,202 m, reliable capacity 77% (sensitivity in `docs/evidence/m1_association/brazil_threshold_sensitivity.csv`). Portugal and India: no limit registered, the phase refuses them; exploratory (OQ-129). Replaces the pooled limit of D-M1-002.

