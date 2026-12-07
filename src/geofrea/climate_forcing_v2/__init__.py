"""F4 v2 chain on ISIMIP3b (METHODOLOGY M-F4-01 to M-F4-07), built as independent additive modules.

Opt-in through `main.py --f4-version v2` (DEC-109); F5 and F6 read its tables through an explicit `climate_dir`. The CMIP6
chain of `geofrea.climate_forcing` stays the default and is untouched. Modules, in the order of the data flow:

- `contracts`: member key, window and table schema.
- `inputs`: select the validated files of the acquisition manifest per (country, model, ssp, variable).
- `series`: read the files into one gap-free, duplicate-free series and reduce it to an annual-mean field.
- `factors`: change factors `delta_rsds`, `delta_wind`, `dT` (no mask applied).
- `diagnostics`: wind distribution and the share outside a candidate range, reported, never applied.
- `products`: atomic writing of the factor table with a manifest, resumable and idempotent.
- `pipeline`, `runner`: integration layer (forcing, hazard context, maps) in `outputs_f4v2`, with its own manifest.
"""