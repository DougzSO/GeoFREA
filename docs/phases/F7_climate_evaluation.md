# F7 climate_evaluation

Phase record of v2. Phase record of the F7 of v2 (`docs/METHODOLOGY.md`, Section 5).

## Contract

Reads: `potential_aggregates_{solar,wind}` (F5); `fleet_risk_{country,regions,components}` (M1); `supply_gap_{members,regions,country}` (M2); `m3_{members,h3_coverage,rho,h4,h5}` and `m3_provenance` (M3). Writes in `climate_evaluation/data`: `f7_members` (one row per metric, axes and member, with unit, state, denominator, source file and field), `f7_ensemble`, `f7_catalog`, `f7_hypothesis_states` (decisions and statuses copied as written) and `f7_provenance` (SHA-256 of every source file, inputs of M3, `official_eligible: false`, `status: provisional`). Configuration: `config/climate_evaluation.yaml`. Preregistered: refused on real data without `prereg-v2`.

Owner verdict (Douglas, 2026-12-21): the phase is conformant to its methodology items. It ran in the official round in BRA, PRT and IND under `prereg-v2-a3` (manifests `success`, DEC-164) and F8 published from it; the Status column below records the test evidence of each row.

## Conformance

| Item | Requirement | Implementation (module:function) | Test | Status |
|---|---|---|---|---|
| M-F7-01 | Synthesis by member of the persisted tables, closed catalogue, whole member matrix, states preserved | `climate_evaluation/pipeline.py::build_climate_evaluation` | `tests/unit/test_climate_evaluation.py` | synthetic tests only |

## Active implementation decisions

- **D-F7-001 (DEC-152; M-F7-01).** `m3_*` tables are compared with the content digests of `m3_provenance`; F5, M1 and M2 tables record no digest of their own, so their file SHA-256 is only recorded. The GCM of a member is its model name without the run id. Upstream run ids are in `consumed_run_ids` of the manifest.

- **D-F7-002 (DEC-154; M-F7-01, M-F7-13).** Schema 1.1: `n_positive`, `n_negative` and `n_zero` of an ensemble row are null when it is `not_comparable`. The phase never marks a product official; `finalize_round` stamps the round (invocation, countries, phases) and publishes the official copy.

- **D-F7-003 (DEC-160; M-F7-13a).** The F7 of PRT and IND holds only the `ghm = not_applicable` members (solar and wind, 15 GCM x SSP) and carries hydro as `not_evaluable` with reason `no_registered_association_limit` in `f7_hypothesis_states`; BRA holds the three GHMs (45 combinations). The finalizer refuses a silent absence. The official F7 outputs of the round were validated unchanged (calculations of `prereg-v2-a2`, conformity under `prereg-v2-a3`); hydro in PRT and IND is on the v3 roadmap (L-313).
