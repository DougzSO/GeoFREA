# Amendment `prereg-v2-a4` of the pre-registration `prereg-v2` (post-round)

| Field | Value |
|---|---|
| Status | Authorized 2026-12-29 (DEC-165, DEC-166). |
| Nature | **Post-round** change of computation speed and of one presentation figure. Decided after the official round of 2026-12-15; not presented as if it had been registered before it. |
| Amends | `prereg-v2-a3` (never moved or replaced) |

## 1. What changes

The code of `grid_alignment` (selector `code:grid_alignment` of PRT, IND and BRA):

- the GLO-30 and FABDEM strip loops keep up to 64 tiles open (12 before) and their two layers use a 1 GB GDAL block cache;
- the WorldCover class counts run on 4 threads when the tile windows do not overlap;
- with FABDEM tiles present, the GLO-30 slope and slope bins are no longer computed.

In `overview` (presentation only), the slope map and table row read the FABDEM slope, the one the eligibility already used.
`scripts/maintenance/build_output_guide.py` (a guide to an outputs folder) is declared outside the registered subset.

## 2. What it does not change

No question, hypothesis, rule, threshold, scenario, member, country, window, cost, parameter, formula or data source. No value read by F3 or a later phase.

## 3. Evidence

Full run from an empty data folder of every phase that is not pre-registered, in PRT, IND and BRA (2026-12-28 and 29), compared with the reference
of the current outputs: 870 reference files, 382 identical, **0 different**, 488 not produced: 202 legacy `artifacts/`, 168 of the 0.1 degree scale
(not run), 96 of the four pre-registered phases, 6 GLO-30 slope rasters (no longer computed) and 16 retired LCOE files. BRA `climate_forcing`
exceeded its hard memory limit once (1030 MB against 960 MB) and was run again with `GEOFREA_MEMORY_CAPS=0`.

The `overview` slope figure and its table row do change (country mean 0.6 to 1.2 degrees lower).

## 4. Publication gate (DEC-166)

The gate of F8 read the highest amendment tag and required its commit to be an ancestor of the commit of the official round, so this tag would have
stopped F8 from publishing the round of 2026-12-15. The gate now reads the tag in force at the round, the highest amendment whose commit is an ancestor
of the commit of the round. The round stays cited under `prereg-v2-a3`; the exception of DEC-164 and every other check are unchanged.
