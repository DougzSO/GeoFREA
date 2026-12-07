# F4 climate_forcing

Phase record of v2. The phase is rebuilt for v2 (see `docs/METHODOLOGY.md`, Section 5); this record starts without decisions.

## Contract

To be written when the phase is built.

## Conformance

| Item | Requirement | Implementation (module:function) | Test | Status |
|---|---|---|---|---|
| M-F4-01 | Member key of F4 v2 `v2_<model>_<ensemble>_<ssp>_<start>_<end>`; `m0` kept; F4 v1 key unchanged | `climate_forcing_v2/contracts.py:MemberKey` | `test_climate_forcing_v2.py::test_member_key_keeps_the_ensemble_label_and_round_trips`, `test_climate_forcing_v2_wiring.py::test_member_ids_of_the_two_chains_cannot_be_confused` | pass |
| M-F4-01 | F4 v2 is explicitly selected; F4 v1 stays the default and is not altered | `main.py:_parse_args`, `climate_forcing_v2/runner.py:run_f4_v2` | `test_climate_forcing_v2_wiring.py::test_v1_is_the_default_and_v2_must_be_chosen`, `test_the_v2_path_runs_only_its_three_phases_in_order`, `test_v1_forcing_builder_is_not_aware_of_v2` | pass |
| M-F4-03, M-F4-06 | `forcing.parquet` of F4 v2: `ForcingRow` columns, `m0` first, one row per cell and member, no NaN | `climate_forcing_v2/pipeline.py:build_forcing_v2` | `test_climate_forcing_v2_wiring.py::test_forcing_is_generated_with_analytical_values_and_intact_members`, `test_a_cell_without_a_valid_factor_stops_the_build` | pass |
| M-F4-06, M-F4-07 | F5 and F6 read the v2 tables through the existing guard and readers; empty `forcing_masked.parquet` | `lcoe_modeling/inputs.py:read_member_ids`, `climate_forcing/forcing.py:assert_forcing_usable` | `test_climate_forcing_v2_wiring.py::test_f5_f6_and_the_figures_read_the_v2_tables` | pass |
| S-05 | The members of 2071-2100 are in their own table pair and enter the climate maps only | `climate_forcing_v2/pipeline.py:build_forcing_v2`, `build_maps_v2` | `test_climate_forcing_v2_wiring.py::test_the_sensitivity_window_goes_to_its_own_pair_and_never_into_the_core_table` | pass |
| M-F1-04, M-F4-05 | Hazard channel of F4 v2: a model enters only with every file of `tasmax` and `pr` | `climate_forcing_v2/pipeline.py:hazard_models`, `build_hazard_context_v2` | `test_climate_forcing_v2_wiring.py::test_hazard_channel_needs_every_file_of_the_model` | pass |
| A-08 | F4 v2 writes only under `outputs_f4v2/`, with its own resumable manifest | `climate_forcing_v2/runner.py:plan`, `pipeline.py:record_phase` | `test_climate_forcing_v2_wiring.py::test_plan_resumes_only_what_the_record_proves_intact`, `test_the_historical_outputs_are_never_written` | pass |

## Active implementation decisions

- **D-F4-015 — Wind factor without mask; reference-wind flag (2026-12-06, DEC-107, OQ-042 C, OQ-043; METHODOLOGY 3.2.0, M-F4-07).** `delta_wind` is kept as computed; `wind_factor_diagnostic_range` only reports. `forcing_masked.parquet` stays empty. `members.yaml` carries `flags` from `reference_wind_baseline_flags` (`LOW_REFERENCE_WIND_BASELINE`: BRA, IPSL-CM6A-LR, SSP5-8.5, 2071-2100; nothing excluded). The with-mask variant is built only for the sensitivity (`wind_mask.py::masked_variant`, `scripts/sensitivity/wind_mask_sensitivity.py`).
- **D-F4-016 — F4 v2 as an opt-in path of the orchestrator (2026-12-07, DEC-109, M-F4-01 option B; METHODOLOGY 3.3.0).** `python main.py <ISO> --f4-version v2` runs `climate_forcing`, `hazard_context` and `climate_maps` of the ISIMIP3b chain (`climate_forcing_v2/runner.py`); the default is the CMIP6 chain. Products go only to `GEOFREA_DATA_DIR/outputs_f4v2/<ISO>/`, with `manifest_f4v2.json` (SHA-256 of each file, git head, scale); nothing under `outputs/` is read for writing. Member key `v2_<model>_<ensemble>_<ssp>_<start>_<end>`, reference `m0`. `forcing.parquet` holds 15 members of 2041-2070 and `m0`; `forcing_sensitivity_2071_2100*` the 15 members of 2071-2100 (climate maps only, S-05). Factors by `climate_forcing_v2/factors.py` (annual means in float64, 3 x 3 wind neighbourhood of `wind_ratio_neighbourhood_cells`, no mask); interpolation to cells by the v1 bilinear function (M-F4-04). `members.yaml` records the source files with their SHA-256 and the per-member diagnostic of `delta_wind` against the interval of `experiments.yaml`; `reference_wind_baseline_flags` (a CMIP6 diagnostic) do not apply to F4 v2: the ISIMIP3b historical wind is W5E5-anchored and agrees across the five models within 1.4 percent (L-267 retired, DEC-110). F5 and F6 ran on these tables for BRA, IND and PRT at 0.05 degree (`scripts/audit/run_f5_f6_f4v2.py`, outputs under `outputs_f4v2/<ISO>/{technical_potential,lcoe_modeling}`, 57 of 57 checks of `validate_f5_f6_f4v2.py` in each country, DEC-110, L-266 retired). The hazard channel takes the models whose `tasmax` and `pr` are complete in the registry (five of five). Figures are drawn at 0.05 degree only (D-11).
