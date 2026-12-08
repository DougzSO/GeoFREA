# 2015soc historical water acquisition: report (2026-12-07)

Scope: watergap2-2e, h08, miroc-integ-land x 5 GCMs x `dis`, `qtot` x BRA, IND, PRT, historical `2015soc` (DEC-111, L-270, OQ-125). 90 outputs.

## Problem and decision

Server `cutout_bbox` jobs, one per (file, bbox), stayed queued for hours; four jobs and one pilot job never started. ISIMIP documents no cancel call, so they were not cancelled remotely. Their ids are kept in the audit folder for a possible contact with ISIMIP support.

| Alternative | Result |
|---|---|
| A. Server cut-out queue | Not usable: jobs queued for hours, no cancel |
| B. Direct download of one global file | Works; 1.2 to 1.5 MB/s |
| C. Global download plus local crop | Chosen. Value-identical to the server cut (BRA, IND, PRT on h08 / gfdl-esm4 / ssp126 / dis) |
| D, E | Not available / not needed; pilots stopped after C was chosen |

## Run

- Script `scripts/data/acquire_isimip3b_water_global.py --run`, one process, started 2026-12-07 19:05 (-03).
- 87 new outputs from 29 global files (14,259 MB), 3 outputs already intact, 0 failures, no ERROR or RETRY event (no `errors.log`).
- 14,950 s (4.15 h), average 0.95 MB/s. The projection of 2.7 to 3.4 h came from the 1.2 to 1.5 MB/s measured earlier and was exceeded.
- Run directory (outside the repository): `GEOFREA_DATA_DIR/logs/climate_acquisition/global_20261207T190523/`.

## Verification

| Check | Result |
|---|---|
| `--verify` (manifest, size, sha256) | 90 planned, 0 not registered, 0 missing, 0 size mismatch, 0 sha256 mismatch |
| Structure (`struct_check.py` here) | 90 of 90: 1,980 monthly steps, 1850 to 2014, cells inside the bounding box, sampled steps not empty |
| Countries, models, variables | BRA, IND, PRT; h08, miroc-integ-land, watergap2-2e; `dis`, `qtot` |
| `_staging/global` | removed after the cuts |

The structural check samples three time steps per file for emptiness; it does not compare values against the ISIMIP source. The value equivalence rests on the proof for the three countries above.

## Not established

- The acquisition is a data-preparation step. Nothing here changes METHODOLOGY or OQ-125; the empirical use in M1 has not run.
- Value equivalence was proved on one (model, GCM, scenario, variable) combination, not on all 90.
