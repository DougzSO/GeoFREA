# F4 v2 (ISIMIP3b) run and validation: evidence

- Date: 2026-12-07, HEAD `a839c95` (nothing committed). Command per country, one after the other, `GEOFREA_MEMORY_CAPS=0`:
  `python main.py <ISO> --f4-version v2 --rerun climate_forcing,hazard_context,climate_maps`. Outputs in `GEOFREA_DATA_DIR/outputs_f4v2/<ISO>/` with `manifest_f4v2.json` (SHA-256, size, git head, scale per file). `outputs/` is never written (DEC-109).
- Result: PRT, IND and BRA exit 0 (three phases `success` each). Logs and `seq.txt` are outside the repository (`_notas_geofrea/v2/f4v2_run02/`).
- `<ISO>_0p05deg_validation.json`: output of `scripts/audit/validate_f4v2_outputs.py <ISO>`, 23 checks per country: PASS 23, FAIL 0 in PRT, IND and BRA. Groups: coverage (cells equal to the F2a raster), values (finite, ranges), grid (0.05 degree lattice), integrity (run manifest hashes, sources of `members.yaml` against the acquisition manifest), consistency (factors recomputed from the raw files with numpy only equal `forcing.parquet`, to 1e-6 at most, float32 storage), maps (39 PNG per country, 2071-2100, five models and three SSPs) and provenance.
- The first validation run found a float32 accumulation error of up to 9.8e-5 K in the annual mean of `tas`; `series.annual_mean` accumulates in float64 and every country was rerun before the results above.
