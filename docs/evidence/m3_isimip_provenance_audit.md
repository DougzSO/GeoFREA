# ISIMIP provenance audit for M3 (Session 6B, 2026-12-10)

Scope: metadata and read-only inspection of local files. No file was downloaded, modified or written under `GeoFREA_data`. Unconfirmed items stay `[NV]`.

## 1. The 120 CRAEI-copied BRA atmospheric files

- The manifest `raw/isimip3b/isimip3b_v2_manifest.json` has 1,425 entries (1,137 `isimip_server`, 8 `isimip_server_global_crop`, 280 `craei_local_copy`). Of the copies, 120 are BRA `rsds` and `sfcwind` (historical 1991-2014 and ssp126, ssp370, ssp585 for 2041-2070); the other 160 are `cwatm` and are not used by M1.
- Each of the 120 files is a regional crop (`lon-74.5to-34.0lat-34.5to6.0`), so its sha256 cannot equal the checksum that the ISIMIP catalogue publishes for the global file. A catalogue hash comparison is therefore not possible and is **not claimed**.
- What was verified (read-only): the sha256 of `gfdl-esm4_r1i1p1f1_w5e5_historical_rsds_..._1991_2000.nc` equals the value in the manifest (`edab3a27...`), so the local copy is the file that the CRAEI manifest recorded (integrity of the copy, not identity with the ISIMIP server file). The other 119 files were not hashed in this session (`[NV]`: only one file was checked).
- The global attributes of that file state: project "Inter-Sectoral Impact Model Intercomparison Project phase 3b (ISIMIP3b)", title "ISIMIP3b bias-adjusted climate input data", institution PIK, summary "CMIP6 daily output data bias-adjusted and statistically downscaled to 0.5 degree horizontal resolution using ISIMIP3BASD v2.5.0 and W5E5 v2.0", references Lange (2019) `10.5194/gmd-12-3055-2019` and Lange (2021) `10.5281/zenodo.4686991` for ISIMIP3BASD. ISIMIP3BASD v2.5.0 with W5E5 v2.0 is the version of the 2021 replacement of the files (earlier files had monthly discontinuities); the attribute was checked on one file only (`[NV]` for the other files).
- Native lattice: the `lat` and `lon` coordinate variables of that file are at quarter-degree offsets of a 0.5 degree lattice (lat 5.75, 5.25, ...; lon -74.25, -73.75, ...). This supports the lattice that M3 assumes (centres at 89.75 - 0.5 k and -179.75 + 0.5 k, id = row * 720 + col) for the BRA crop (L-294); it is not proof for every country file.

## 2. Datasets and DOIs

| Item | Status |
|---|---|
| Atmospheric ISIMIP3b dataset DOI `10.48364/ISIMIP.842396.1` | version 1.1, issued 2021-05-15, licence CC0 (official DOI metadata, consulted earlier in the session) |
| W5E5 registry DOI `10.48364/ISIMIP.342217` | recorded in `raw/w5e5/w5e5_registry.json`; its version and licence were not re-read (`[NV]`) |
| Water (2015soc) files, `OutputData/water_global/MIROC-INTEG-LAND/...` | cited by the umbrella DOI `10.48364/ISIMIP.230418.9` (v1.9); provider and licence of the listing not read (`[NV]`) |
| `MIROC-INTEG-LAND` provider | not confirmed (`[NV]`) |
| Licence of the ISIMIP3b atmospheric files used | CC0 for `842396.1`; the others `[NV]` |

## 3. Corrections

- Frieler et al. (2024), `10.5194/gmd-17-1-2024`, is the protocol paper of ISIMIP3a, not of ISIMIP3b. METHODOLOGY 9.0.0 corrects the reference; a peer-reviewed citation of the ISIMIP3b protocol is `[NV]` (the protocol is published at protocol.isimip.org).
- `w5e5_registry.json` cites "Frieler et al. 2021" for the bias adjustment; it lies in the read-only data directory and was not changed. A documentary basis for the correct citation is Lange (2019) and the file attribute above; the registry text needs the owner's decision to be edited.
- No title, author list, DOI or licence was inserted without confirmation.

## 4. Not done

- The ISIMIP API file-level metadata and checksums of the global files were not queried, so no catalogue hash comparison exists.
- The 119 other local files were not opened.
