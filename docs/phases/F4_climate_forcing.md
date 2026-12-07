# F4 climate_forcing

Phase record of v2. The phase is rebuilt for v2 (see `docs/METHODOLOGY.md`, Section 5); this record starts without decisions.

## Contract

To be written when the phase is built.

## Conformance

| Item | Requirement | Implementation (module:function) | Test | Status |
|---|---|---|---|---|

## Active implementation decisions

- **D-F4-015 — Wind factor without mask; reference-wind flag (2026-12-06, DEC-107, OQ-042 C, OQ-043; METHODOLOGY 3.2.0, M-F4-07).** `delta_wind` is kept as computed; `wind_factor_diagnostic_range` only reports. `forcing_masked.parquet` stays empty. `members.yaml` carries `flags` from `reference_wind_baseline_flags` (`LOW_REFERENCE_WIND_BASELINE`: BRA, IPSL-CM6A-LR, SSP5-8.5, 2071-2100; nothing excluded). The with-mask variant is built only for the sensitivity (`wind_mask.py::masked_variant`, `scripts/sensitivity/wind_mask_sensitivity.py`).
