# Pre-registered subset version 7 (DEC-153)

Technical record. No definitive digest was computed and the tag `prereg-v2` does not exist. A candidate computed without reading the data is not a registration.

## Keys (per country: 82; version 6: 34, all kept with the same value)

| Prefix | Keys | Content |
|---|---|---|
| `parameters:` | 4 | ranges and sensitivities (version 6) |
| `experiments:` | 4 | sensitivity window and F4 parameters (version 6) |
| `climate_acquisition:` | 20 | products, windows and pins (version 6) |
| `fleet_risk:`, `supply_gap:`, `adaptive_expansion:` | 3 | whole decision files (version 6) |
| `raw_inputs:` | 3 | input manifests `common`, country, `documents` (version 6) |
| `config_fingerprint:<phase>` | 16 | configuration each scientific phase reads, validated, defaults resolved |
| `code:<phase>` | 16 | `code_fingerprint` of each scientific phase |
| `code:entry_point`, `code:wiring`, `code:maintenance`, `code:generator` | 4 | `main.py` without what only draws; 24 modules no scientific phase reaches; 11 scripts; 4 modules and the digest script |
| `file:` | 5 | `climate_acquisition_2015soc.yaml`, `deferred_checks.yaml`, `hypotheses.yaml`, `official_scope.yaml`, `phases.yaml` (without the drawing phases) |
| `environment:` | 6 | python, platform, packages (16), native libraries (6), lock file, differences from the lock |
| `generator:algorithm` | 1 | algorithm id, subset version, `FINGERPRINT_ALGO_VERSION` |

Scientific phases: data_acquisition, data_quality_audit, grid_alignment, external_inputs, siting_layers, land_eligibility, climate_forcing, hazard_context, hydrology_forcing, technical_potential, lcoe_modeling, external_validation, fleet_risk, supply_gap, adaptive_expansion, climate_evaluation.

## Module partition (230 files of `src/geofrea`)

Scientific phases 160; wiring 24; generator 4; presentation 38; write mechanics 5; outside (logging, power, memory) 5. `tests/unit/test_preregistration_v7.py` requires each module, `config/` file and `scripts/maintenance` script to be covered or declared outside.

## Entry point

Out of `code:entry_point`: the functions `climate_maps_run`, `lcoe_maps_run`, `potential_maps_run`, `results_synthesis_run`, `overview_run`, `thesis_phase_graph` and `_draw_country_comparisons`, the `PhaseSpec` of the drawing phases and the imports of presentation modules. The order of the phases, `requires`, `produces`, the gates, the guards and the calls of the scientific phases stay (tests). A module that any computational module or the remaining `main.py` imports is not presentation (`core.equivalence` is wiring).

## Memory invariance

`tests/unit/test_memory_invariance.py`: F6 solar and wind with one block against one cell per block, all parquet tables equal (identity columns exact, floats within V-01); every `memory_budget.*` call in `src` is the `peak_mb=` of the guard. Not compared: a full run under two budgets.

## Official environment (`.venv`, recorded in `requirements.lock`, 77 distributions)

Windows amd64, Python 3.11.9; numpy 2.4.6, pandas 3.0.6, pyarrow 25.0.1, scipy 1.17.1, xarray 2026.7.0, rasterio 1.4.4 (GDAL 3.10.3), pyogrio 0.13.0 (GDAL 3.12.4), shapely 2.1.2 (GEOS 3.13.1), pyproj 3.7.2 (PROJ 9.5.1), geopandas 1.1.4, netCDF4 1.7.4 (NetCDF 4.9.3, HDF5 1.14.6). `exactextract` is imported by no file of the repository and is not installed. The reconstruction from the lock is not demonstrated (L-310).

## Environment reconstruction (2026-12-14)

A new virtual environment outside the repository, on the same machine: `pip install --require-hashes -r requirements.lock` installed the 77 pinned distributions; `pip install --no-deps -e .` installed the project. `pip check` reported no broken requirement, `lock_differences` was empty, and the distributions and the native libraries (GDAL 3.10.3 and 3.12.4, GEOS 3.13.1, PROJ 9.5.1, NetCDF 4.9.3, HDF5 1.14.6) were identical to those of `.venv`, which was not modified. The only source distribution is `pvcz`; every other file is a wheel.

## Import warning of netCDF4

`numpy.ndarray size changed` is emitted when `netCDF4/_netCDF4.pyd` (1.7.4, wheel `cp311-abi3-win_amd64`) is imported: the wheel was compiled against the opaque array struct (16 bytes) and the running numpy reports 96. A larger struct at run time is binary-compatible; a netCDF round trip of an array with NaN returned equal values. The warning is not silenced.

## Candidate digest and checks (2026-12-14)

Every listed input was read and matched (BRA 1830 files, 75.37 GB; IND 968, 39.36 GB; PRT 128, 7.08 GB; 72 legacy CMIP6 files per country checked for presence only; 416 climate files per country). Candidate aggregate `2af14543d6d7456b80d113946a2b53179cb7e34576d09cb390145724ef64cf9b`; 82 keys per country, the 34 keys of version 6 unchanged. Nothing was registered. In the rebuilt environment the pertinent tests gave 243 passed and 1 skipped.

## Registration (2026-12-14)

Annotated tag `prereg-v2` (object `04af58b9b63eccb7e36a7d380365d86fe2cd5eee`) on commit `53e72fc38e33b26b23fc5fb05ba26454d0874cd5`, pushed. Its message is the candidate above, key by key (aggregate `2af14543d6d7456b80d113946a2b53179cb7e34576d09cb390145724ef64cf9b`). `preregistration_digest.py --check` after the push: every listed input read and matching, the subset of BRA, IND and PRT equal to the tag; the guard accepts the three countries. This section supersedes the statement above that nothing was registered. No phase was run.
