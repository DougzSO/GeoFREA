# Value verification of the future 2015soc `dis` products

Run on 2026-12-13 with `scripts/data/verify_2015soc_values.py --future --run` (one temporary file at a time). Closes OQ-133 (DEC-145).

## Scope

135 local products: `dis`, `2015soc`, 2015-2100, ssp126, ssp370 and ssp585; h08, miroc-integ-land and watergap2-2e x 5 GCMs x BRA, PRT, IND. They are cut from 45 global files, three products per file. The correspondence is read from the acquisition plan (`isimip3b_v2_plan.json`) and recorded per row of the report. `qtot` is not covered.

## Method

The sha512 of each global file in the ISIMIP catalogue must equal the plan. The official cut-out service (`files.isimip.org/api/v2`, `cutout_bbox`) then cuts that file to the bounding box of the country, and the cut is compared with the local product: dimensions, coordinates, time numbers, calendar and units, fill values and every value with its NaN positions. A cut is deleted only after an EQUAL row is written.

## Pilot

h08, gfdl-esm4, ssp126, PRT: job `1f3c765ce8d971d3aebd5e04ea982db16ab1a5c5`, 1,052,640 values, 0 differences, maximum absolute difference 0.0. The pilot archive is kept in `_verification/2015soc_dis_future/`.

## Result

135 of 135 `EQUAL`; 45 of 45 global files; 527,604,840 values, 0 differ. Catalogue sha512 equal to the plan in every row; local sha256 equal to the manifest in every row.

In the first pass 132 rows were `EQUAL` and 3 were `NOT_COMPARED` because of a name-resolution failure on the network (no comparison took place). The script was run again and compared those 3: all `EQUAL`.

## What is established

| Claim | Basis |
|---|---|
| Integrity of the local copy | local sha256 equals the manifest |
| Identity of the source | catalogue sha512 equals the plan; the cut itself has no published checksum |
| Value equivalence | every value of the local product equals the official cut-out |

No physical validation of the simulated discharge is claimed.

## Report

`future_dis_value_report.csv` (one row per product). Sha256 `ef1524c950f42778d283a772c5d23a2bf32048882971e3618e0fc82f3b262e1b`.
