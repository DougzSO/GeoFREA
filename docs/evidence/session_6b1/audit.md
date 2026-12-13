# Session 6B.1 audit (2026-12-13)

Base: `4af9687` (equal to `origin/main`), METHODOLOGY 9.0.0. No phase executed, no download, nothing written under the data directory.

## `--plan` before and after M3

Both runs list every registered phase for BRA, PRT and IND without `--real-run` (`plan_c8d6c9c.txt`, `plan_4af9687.txt`; `c8d6c9c` exported with `git archive`). The only difference is the new line `adaptive_expansion: execute, no manifest entry`. The SHA-256 of the manifests is unchanged by the runs.

| Occurrence | Present before M3 | Cause |
|---|---|---|
| `lcoe_modeling` `execute` (configuration) | yes, same fingerprints | F6 cost scenarios of COMMAND 309 (DEC-120), recorded in STATUS; justified |
| `lcoe_maps` `execute` (code) | yes | same change |
| `climate_forcing` `refused` | yes, same message | the manifest holds the v1 artifact keys; F4 v2 declares two more (DEC-109, DEC-111); needs `--rerun` |
| `external_validation`, `results_synthesis` `stale_upstream` | yes | state already in the manifests |
| M1, M2, M3, `hydrology_forcing` `execute` | M1, M2 yes; M3 new | never run |
| F1 to F5 (except F4), maps and overview | `resume` | unchanged |

No fingerprint was changed.

## Open items

| Item | Result | Evidence |
|---|---|---|
| OQ-007 | already closed with limitation | no hazard enters a loss function |
| OQ-051 | v1 item, not open in v2 | `hazard_thresholds` stay null; no v2 phase or hypothesis consumes them |
| OQ-122, 134, 135, 137, 138 | closed with limitation (DEC-143) | M3 and M2 synthetic tests; `low_risk` appears only in tests that assert its absence and in explanatory text |
| OQ-136 | partly closed | overlap: L-292. Open: `C_m` is never emitted (`main.py` passes no `potential` to M2) |
| OQ-132 | open | `m3_coverage_fleet` measures it in Session 8B |
| OQ-133 | open | below |
| OQ-131 | open, owner decision (aggregation of national totals under cost scenarios) | |
| OQ-097, 099 to 103, 106 | open, owner engineering decisions; none consumed by M1 to M3 results | |
| OQ-098 | open, owner decision | only the ledger row remains; the question (F8 LaTeX never compiled) is in the history of `OPEN_QUESTIONS.md` |

## OQ-133

`future_dis_local_checks.py` over the 135 future products: 135 sha256 equal to the manifest; `float32`, `m3 s-1`, fill and missing 1e20; 1,032 months 2015-01 to 2100-12, contiguous; 90 `proleptic_gregorian` and 45 `365_day`; 0.5 degree grid inside the bbox, equal to the historical product; NaN mask equal to the historical one and constant in time; no infinite value; range 0 to 456,645 m3/s (527,604,840 values, NaN included). The maximum is reported, not judged.

This proves copy integrity and internal consistency. It does not prove identity with the ISIMIP source or value equivalence.

The 45 references (`2015soc_acquisition/future_dis_references.csv`, 11,655,944,511 bytes) were not found by file name under the data directory, the shared raw directory, the CRAEI and geoworld directories or `D:\Douglas`. Source: the ISIMIP repository, `global_path` of the CSV, catalogue sha512. Storage: one file at a time (about 0.27 GB), deleted after a clean comparison. `verify_2015soc_values.py` covers the historical scenario and needs a small extension for the future ones.

## Provenance (ISIMIP and W5E5)

`m3_isimip_provenance_audit.md` marks the unread items `[NV]` and claims one file only. No correction needed.
