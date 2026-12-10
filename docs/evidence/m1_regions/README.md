# Evidence: region source of H1 (OQ-130, DEC-117)

Audit of the GADM 4.1 level-1 region of each hydro plant against the GEM `subnational_unit`, for BRA, PRT and IND. Rule: methodology M-M1-08 (point in polygon, exact coordinates only, nothing guessed for a point outside every polygon or on a boundary between different names).

Reproduce (read-only on GEM and GADM; writes only to the directory given):

    python scripts/data/audit_m1_regions.py <out_dir>

Files: `gadm_provenance.json` (sha256 of every .shp/.dbf/.shx/.prj/.cpg of levels 0 and 1, CRS EPSG:4326, feature counts, validity, level-0 check against `config/countries.yaml`), `region_audit_summary.csv`, `region_audit_plants.csv` (one row per plant, no geometry), `region_audit_divergences.csv`, `region_audit.txt`. `region_audit_v1_mainland.*` is the earlier audit on the derived `_1_mainland` files, kept for history and superseded.

Source: GADM version 4.1, https://gadm.org. Licence: academic and non-commercial use only; redistribution of the data is not permitted, so no GADM geometry is stored in this repository or in any output; only names, GIDs and hashes are recorded. Cite as "GADM 4.1, https://gadm.org".

Reading the counts: eligibility is at least 5 plants and at least 5% of the reliable capacity of the country, with plants that have no region kept in the denominator (M-F7-14). Over the assigned capacity only, Brazil has 10 eligible regions; with Itaipu (no polygon, 6.36% of the capacity) in the denominator it has 7. PRT has 3 and IND has 6 over the exact-coordinate plants (a proxy: no association limit is registered for them). See `docs/LIMITATIONS.md` L-277.
