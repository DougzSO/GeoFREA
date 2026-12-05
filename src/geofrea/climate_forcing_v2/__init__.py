"""F4 v2 chain on ISIMIP3b (METHODOLOGY M-F4-01 to M-F4-07), built as independent additive modules.

Not wired into the orchestrator and not read by F5 or F6: the integration depends on author verdicts (OQ-118). The
CMIP6 chain of `geofrea.climate_forcing` is untouched. Modules, in the order of the data flow:

- `contracts`: member key, window and table schema.
- `inputs`: select the validated files of the acquisition manifest per (country, model, ssp, variable).
- `series`: read the files into one gap-free, duplicate-free series and reduce it to an annual-mean field.
- `factors`: change factors `delta_rsds`, `delta_wind`, `dT` (no mask applied).
- `diagnostics`: wind distribution and the share outside a candidate range, reported, never applied.
- `products`: atomic writing of the factor table with a manifest, resumable and idempotent.
"""