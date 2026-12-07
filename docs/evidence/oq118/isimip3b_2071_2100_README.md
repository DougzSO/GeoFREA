# ISIMIP3b 2071-2100 acquisition (OQ-118): evidence

- Data: ISIMIP3b bias-adjusted atmospheric InputData, daily, w5e5, 0.5 degree; variables `rsds`, `tas`, `sfcwind`; five models (gfdl-esm4, ipsl-cm6a-lr, mpi-esm1-2-hr, mri-esm2-0 with `r1i1p1f1`, ukesm1-0-ll with `r1i1p1f2`); ssp126, ssp370, ssp585; blocks 2071-2080, 2081-2090, 2091-2100; countries BRA, IND, PRT (server-side bounding-box cut-out, ISIMIP files API v2).
- Reference: Lange, S. and Buechner, M. (2021), ISIMIP3b bias-adjusted atmospheric climate input data (v1.1), ISIMIP Repository, DOI 10.48364/ISIMIP.842396.1; licence CC0.
- Query: ISIMIP data API `https://data.isimip.org/api/v1/datasets/` with `simulation_round=ISIMIP3b`, `climate_variable`, `climate_forcing`, `climate_scenario`, `bias_adjustment=w5e5`, filtered to `product=InputData`, `time_step=daily`; a request with several different datasets is a recorded gap, never chosen.
- Files: `isimip3b_2071_2100_files.csv` (405 rows: manifest path, local SHA-256, size, global path and the catalogue checksum of the global file, access time). The NetCDF files are in `GEOFREA_DATA_DIR/raw/isimip3b` and not in Git.
- Volume: 17.56 GB downloaded (BRA 9.66, IND 5.88, PRT 2.02) against 19.33 GB estimated by the plan items of these files.
- Checks: every file passed the scientific validation before promotion (variable, unit, calendar, dates, grid, values); `verify` re-read all 1,425 manifest entries (0 missing, 0 size, 0 hash differences) on 2026-12-06.
- Not Git-tracked: credentials are not used by this acquisition.
