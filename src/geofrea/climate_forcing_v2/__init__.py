"""F4 v2 chain on ISIMIP3b (METHODOLOGY M-F4-01 to M-F4-07), built as independent additive modules.

The official forcing chain of the thesis (OQ-126, DEC-111): the phases `climate_forcing`, `hazard_context` and `climate_maps` of the orchestrator run it for
every real country (`main.py --f4-version auto|v1|v2`). The CMIP6 chain of `geofrea.climate_forcing` is legacy and stays selectable with `--f4-version v1`. Modules, in the order of the data flow:

- `contracts`: member key, window and table schema.
- `inputs`: select the validated files of the acquisition manifest per (country, model, ssp, variable).
- `series`: read the files into one gap-free, duplicate-free series and reduce it to an annual-mean field.
- `factors`: change factors `delta_rsds`, `delta_wind`, `dT` (no mask applied).
- `diagnostics`: wind distribution and the share outside a candidate range, reported, never applied.
- `products`: atomic writing of the factor table with a manifest, resumable and idempotent.
- `pipeline`: integration layer (forcing, hazard context, maps and their output models); the orchestrator of `main.py` registers the artifacts.
"""