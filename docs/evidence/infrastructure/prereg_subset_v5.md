# Pre-registered subset version 5 and input gate of a resume (DEC-149)

## Subset

Version 4 (commit `d235e4c`, `src/geofrea/core/preregistration.py`) pinned the parameter selectors, `windows.sensitivity`, the acquisition selectors with `manifest_pin` (base manifest) and the files of M1 to M3. No tag was created from it and no digest of it was registered.

Version 5 keeps all of them and adds:

| Added key | Content |
|---|---|
| `manifest_2015soc_file`, `manifest_2015soc_pin` | schema 1, 90 entries, `440f59a85d795537e4142ce658d870c2bb2f2be185e72036f29da037d7e9fda2` |
| `hazard_registry_file`, `hazard_registry_pin` | 120 entries, `b922365e1617ac09b170261fa2599b863be78651971a9776964dbedbf1e5b5e7` |
| `era5_gust_sha256.{iso}` | SHA-256 of `<ISO>_fg10_annual_max.nc` |
| `gcm_ensemble.wind_ratio_neighbourhood_cells`, `gcm_ensemble.hazard_windows_available`, `hazard_indicators` | F4 parameters that change a value of a climate product |

The pins were computed from the records on disk (read-only); `scripts/maintenance/preregistration_digest.py` accepts the records of BRA, IND and PRT. The base `manifest_pin` is unchanged. The definitive digest is not computed for registration and the tag `prereg-v2` does not exist.

## Cost of the gate

Measured on 2026-12-14 on the development machine, one process, real files, read-only, by calling the three gate functions; a file already in the operating system cache reads faster than these values.

| Country | `climate_forcing` (315 files) | `hazard_context` (41 files) | `hydrology_forcing` (60 files) | Total |
|---|---|---|---|---|
| PRT | 4.61 GB, 59 s | 1.04 GB, 17 s | 0.05 GB, 5 s | 5.70 GB, 81 s |
| IND | 13.37 GB, 171 s | 3.28 GB, 34 s | 0.70 GB, 10 s | 17.35 GB, 215 s |
| BRA | 21.94 GB, 199 s | 6.32 GB, 57 s | 1.36 GB, 14 s | 29.62 GB, 270 s |

No file was hashed twice. The files are read in blocks. A run pays only the gates of the F4 phases its targets need; a phase that executes reads its files once, in its own build.
