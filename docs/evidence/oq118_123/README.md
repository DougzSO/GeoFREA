# 0.1 degree regeneration (PRT, IND, BRA) and closure of OQ-118 and OQ-123: evidence

- Date: 2026-12-07, HEAD `019c0fe` (nothing committed). Command per country, one after the other, `GEOFREA_MEMORY_CAPS=0`, 1.1 to 1.4 GB free RAM:
  `python main.py <ISO> --scale 0p1deg --phases external_inputs,climate_forcing,hazard_context,technical_potential,lcoe_modeling --real-run`.
  `climate_maps` and `overview` were not run (D-11: no 0.1 degree figures). The 0.05 degree outputs were not touched.
- Result: PRT, IND and BRA exit 0, ten phases `success` each (`run_seq.txt`: IND 13.8 min, BRA 25.1 min; PRT about 5 min). Warnings: ERA5 gust native-cell distance (15, 117 and 133 cells) and access road not billed (known).
- Previous outputs: archived by DEC-107 in `_archive/<ISO>/0p05+0p1/pre-oq043-promotion-20261206/`; `ARCHIVE_MANIFEST.csv` re-verified before the run: 350, 330 and 330 of 350, 330 and 330 files with the recorded SHA-256, 0 missing.
- `SHA256_new_0p1_outputs.csv`: SHA-256 and size of the 66 `__0p1` files of each country (198). `compare_0p1_old_vs_new.csv`: file by file against the archive.
- Comparison: identical in bytes 29 (PRT), 29 (IND), 17 (BRA); `only_new` 30 per country are the F2b/F3 and summary files that were resumed and never archived. Different:
  - PRT and IND: `forcing`, `forcing_masked`, `hazard_context`: same rows and values (differences in the file bytes only); `members.yaml` gains `wind_factor_diagnostic_range`; the F5 aggregates gain the additive `member_flags` column (empty).
  - BRA: `forcing_masked` 10,810 to 0 rows and `delta_wind` NaN 443,338 to 432,528 (no mask, DEC-107); wind rows of F5 and F6 grow (e.g. central 1,504,207 to 1,506,755) by the cell-members the mask used to remove; `ensemble_wind` `n_members` and `incomplete_ensemble` change; the wind aggregates change in cell counts, area, P and E; `member_flags` is `LOW_REFERENCE_WIND_BASELINE` only for `m_ipsl_cm6a_lr_ssp585_2071_2100` (3 scenarios, wind and solar rows).
  - Solar, hazard and land eligibility of BRA: no value change. All differences belong to the DEC-107 classes (no mask, flag, diagnostic range); none is unexplained.
- Tests: `ruff check` all passed; synthetic end-to-end passed (twice); hand validators: wind 19 of 19, solar 17 of 17; full suite `-n 2`: 2,635 passed, 2 skipped (20 min 31 s).
- Logs, parameters and the hand-validation reports are in `_notas_geofrea/v2/oq118_123_regen01/` (outside the repository).

## Addendum (2026-12-07, DEC-109)

- `hazard_copy_mpi_ukesm.csv`: 48 files (MPI-ESM1-2-HR and UKESM1-0-LL, historical and three SSPs, `tasmax` and `pr`, three countries), 4.26 GB, copied from the CRAEI archive (read only) to `raw/isimip3b/<ISO>/` by `scripts/data/copy_isimip3b_hazard_craei.py`; SHA-256 equal on both sides, registered in `isimip3b_registry.json` (120 entries, all complete). Only 2041-2070 for the scenarios; 2071-2100 hazard was not acquired (L-265).
- The five-model `hazard_context` is in `outputs_f4v2` (`docs/evidence/f4v2/`); the historical `hazard_context` of the v1 chain is unchanged.
