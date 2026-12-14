# Input manifests, integrity gate and pre-registered subset version 6 (DEC-150)

## Manifests

`config/raw_inputs/` holds paths relative to the data root (or to the repository), SHA-256, size, class, consumers, hash origin and the source table. No raw data and no local absolute path. Versions 1 to 5 of the subset and the earlier data manifests are unchanged.

| File | Entries | Content |
|---|---|---|
| `common.json` | 108 | 80 computational historical (72 of them global CMIP6 files, presence only), 11 computational prospective, 16 validation historical, 1 validation prospective; W5E5 `tasmax` listed as not consumed |
| `BRA.json` | 1800 | 1779 computational historical, 20 computational prospective, 1 validation prospective |
| `IND.json` | 938 | 892 computational historical, 45 computational prospective, 1 validation prospective |
| `PRT.json` | 98 | 77 computational historical, 20 computational prospective, 1 validation prospective |
| `documents.json` | 176 | provenance documents, 9 historical and 167 prospective; every licence `not_located` |

The subset version 6 adds `raw_inputs:common`, `raw_inputs:<ISO>` and `raw_inputs:documents` (SHA-256 of the canonical JSON of each manifest). The definitive digest is not computed for registration and the tag `prereg-v2` does not exist.

## Plan comparison

`python main.py <ISO> --plan` for BRA, IND and PRT, before and after the gate: `data_acquisition`, `data_quality_audit`, `grid_alignment`, `siting_layers`, `land_eligibility`, `external_inputs` and `overview` (by dependency) change from `resume` to `resume_pending_input_check`; every other action and every reason is unchanged. No phase becomes stale or executes because of the gate.

## Cost of a full read

Measured on 2026-12-14 on the development machine, one process, real files, read-only, no metadata cache; a file already in the operating system cache reads faster than these values.

| Country | Raw inputs | Climate files (315, 41, 60) | Peak RAM |
|---|---|---|---|
| PRT | 128 files, 7.08 GB, 101 s (72 more checked for presence) | 160 s | 219 MB |
| IND | 968 files, 39.36 GB, 621 s (72 more presence) | 212 s | 219 MB |
| BRA | 1,830 files, 75.37 GB, 679 s (72 more presence) | 274 s | 219 MB |

The three countries in one process: 2,050 s (about 34 min), peak 219 MB. A file shared by countries or phases is hashed once, so the files read were 128, 941 and 1,803. No file was refused: none absent, different or unlisted.
