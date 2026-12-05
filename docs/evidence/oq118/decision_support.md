# OQ-118: decision support for the F4 v2 chain (2026-12-05)

Prepared for Douglas. Nothing here is a decision; no threshold or identifier was changed.

## 1. The `member` key (M-F4-01 verdict pending)

Facts:
- The acquisition manifest (543 atmosphere entries at the time of writing) holds five models with one ensemble member each: gfdl-esm4, ipsl-cm6a-lr, mpi-esm1-2-hr, mri-esm2-0 with `r1i1p1f1`, and ukesm1-0-ll with `r1i1p1f2`. The label is in the ISIMIP file name (`isimip_file`), not in a separate manifest field.
- The v1 chain keys members as `m_<cds_name>_<ssp>_<start>_<end>` (`member_id` in `climate_forcing/members.py`); no ensemble label. Its six CMIP6 models (GFDL-ESM4, MIROC6, ACCESS-CM2, IPSL-CM6A-LR, CNRM-CM6-1, MRI-ESM2-0) differ from the five ISIMIP3b models (MPI-ESM1-2-HR and UKESM1-0-LL are not in v1; MIROC6, ACCESS-CM2 and CNRM-CM6-1 are not in ISIMIP3b).
- Same model name, different dataset: a v1 id for `gfdl_esm4` (CMIP6 raw) and a v2 id for `gfdl-esm4` (ISIMIP3b bias-adjusted) would refer to different data; hyphen vs underscore is the only visible difference.

Risk: with the v1 schema a second ensemble member of one model, or the CMIP6 and the ISIMIP3b version of one model, can collide or be confused; UKESM's `f2` would be silently dropped.

Options:
- A. Keep the v1 schema `m_<model>_<ssp>_<window>`. Simple; no ensemble label; ambiguous across sources.
- B. v2 schema with a version prefix and the ensemble label, `v2_<model>_<ensemble>_<ssp>_<start>_<end>` (implemented in `climate_forcing_v2.contracts.MemberKey`, parseable, never equal to a v1 id), plus separate `model`, `ensemble`, `ssp`, `window` columns.
- C. Composite key of separate columns only, no string id. Most explicit; breaks consumers that join on `member`.

Recommendation: B (identity includes the ensemble label and the data version; v1 ids untouched). Not applied to any consumer.

## 2. Wind bound (`wind_factor_valid_range` [0.5, 1.5], OQ-042 option C, unsourced, OQ-043)

Probe: `delta_wind` (3x3 neighbourhood ratio, annual means, 1995-2014 reference, 2041-2070 window) from the acquired ISIMIP3b files, read only, PRT and IND, 5 models x 3 SSPs; BRA not probed yet (large files). Units m s-1, no missing values in the files that passed validation.
- PRT: `delta_wind` 0.877 to 1.035 in every member; reference wind 1.9 to 8.4 m/s; share outside 0.5-1.5: 0.
- IND: 0.343 to 1.309. Only mri-esm2-0 ssp585 leaves the range: 0.93% of cells outside 0.5-1.5 (2.5% outside 0.7-1.3; p1 = 0.51), where the future minimum wind falls to 0.22 m/s against a reference minimum of 0.45. Other members: 0 to 0.05% outside 0.7-1.3.
- The values are coherent with the physical range checked at acquisition (0 to 80 m/s, nothing outside).

Layers (kept apart): physical validity (file level, done at acquisition); data quality (no missing, grid, units: done); statistical plausibility (the percentiles above); modelling bound (the [0.5, 1.5] mask of OQ-042 C, which has no source).

Alternatives: (1) keep [0.5, 1.5] as in v1: masks 0.93% of IND for one member, none elsewhere probed; consistent with the v1 decision. (2) No mask, report only (`climate_forcing_v2.diagnostics.wind_report`): keeps every cell, leaves low-wind artefacts in F5. (3) Another range: no source, would be arbitrary.
Recommendation: (1), until a source exists, and re-evaluate after BRA is probed; keep the share masked per member in the manifest. Not applied: v2 `change_factors` applies no mask.
