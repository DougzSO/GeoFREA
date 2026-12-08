# M1 fleet_risk

Methodology items: M-M1-01 to M-M1-07, M-F7-14, U-09, V-06, L-270 to L-273

## Contract

To be written when the phase is built. Inputs: the canonical GEM table (`raw/gem_canonical/`), `hydrology_forcing` (`delta_dis`), HydroRIVERS and HydroBASINS, the F4 and F5 capacity-factor change for solar and wind. No reference generation and no MWh per plant.

## Conformance

| Item | Requirement | Implementation (module:function) | Test | Status |
|---|---|---|---|---|
| M-M1-01, OQ-120 | Canonical GEM table of hydro, solar and wind, all statuses, hydro typology kept, binational units kept, no `has_storage`, licence per record by `Other IDs (unit/phase)` (TZ ID: CC-BY-NC-4.0), unknown stays `unassigned`, atomic build, manifest with sha256 | `scripts/data/build_gem_canonical.py` | `test_build_gem_canonical.py` (18 tests incl. the real xlsx reader and the crosswalk) | built; licence separation not proved (L-271), OQ-120 open |
| M-M1-02, M-M1-03 | `S_i = delta_dis_i - 1`; `L_i = P_i max(0, -S_i)`; `S_region = sum(P_i S_i) / sum(P_i)`; a negative ratio raises; undefined S leaves the denominator | `fleet_risk/hydro_metrics.py` | `test_fleet_risk_kernels.py` | pass (synthetic) |
| M-F7-14, U-09 | 2/3 sign agreement over the combinations; cancellation index (H1); Gini and top share with no default fraction (H2) | `fleet_risk/hydro_metrics.py` | `test_fleet_risk_kernels.py` | pass (synthetic); thresholds in `prereg-v2` |
| M-M1-06 | Classes `reliable`, `approximate`, `unassociated`; limit = P95 of the exact-coordinate distances; fewer than 20 exact plants refuse to calibrate; approximate coordinates are never reliable | `fleet_risk/association.py` | `test_fleet_risk_kernels.py` | pass (synthetic); limit provisional (L-272) |
| M-M1-07 | Coverage by count and capacity for every class and country, empty classes shown; basin-level interval of exposure | `fleet_risk/association.py:coverage`, `hydro_metrics.py:exposure_interval` | `test_fleet_risk_kernels.py` | pass (synthetic) |
| V-06 | The GEM tables never reach another phase | existing guard | the GEM isolation tests of F7b | unchanged |

## Active implementation decisions

- **D-M1-001 — Option A (2026-12-08, DEC-113, OQ-119).** Proportional sensitivity, no cap or damping, no run-of-river or reservoir function; plants are reported by type. The indicator is a hydrological sensitivity and an exposure by capacity, never MW or MWh lost.
- **D-M1-002 — Association (2026-12-08, DEC-113).** Read-only diagnostics on the real GEM table (nothing written): 665 hydro units in scope in BRA, IND and PRT; exact-coordinate nearest-reach distance P50 165 m, P90 718 m, P95 1,069 m, P99 2,467 m (pooled, 531 units); P95 by country BRA 827 m, IND 1,705 m, PRT 525 m. Capacity with exact coordinates: BRA 99.9%, PRT 85.5%, IND 37%. The pooled P95 is the provisional limit; a per-country limit is not used because the Indian scatter would widen the limit of the other countries. HydroBASINS and an independent verification set are not acquired (L-272).
- **D-M1-003 — Generation per country (2026-12-08).** ONS (BRA), CEA (IND) and DGEG/REN (PRT) are complementary context or external validation; M1 does not need them, and no individual generation is built from them.
