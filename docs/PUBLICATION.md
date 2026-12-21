# PUBLICATION.md: publication products, attribution and rules

Current state of the publication layer. Licences and notices of third-party sources are in `THIRD_PARTY_NOTICES.md`; the code licence is in `LICENSE`; the citation of the software is `CITATION.cff` (ORCID of the author included; no DOI, no release date, no co-author is invented).

## Products

The thesis outputs `T-M1`, `T-M2`, `T-M3`, `T-R1`, `T-R2`, `T-R3`, `T-R9`, `T-R11`, `T-O3` are written by F8 (`results_synthesis`) to `outputs/<ISO>/results_synthesis/` and `outputs/thesis/` of the data directory, never to the repository. Each product has a `.provenance.json` (run id, code fingerprint, official round, SHA-256 of the sources). F8 publishes only from the official V2-5 round (D-F8-021). The maps of the climate, potential and cost phases (0.05 degrees) are products of their phases and are listed in the phase records.

## Attribution policy for figures and tables

1. A caption names the sources actually used in the product, in the form given in `THIRD_PARTY_NOTICES.md`; no generic credit stands in for a specific one.
2. A map states its resolution (0.05 degree analysis grid), its CRS and its period (reference 1995-2014; window 2041-2070).
3. A product that depends on a declared limitation carries the standard note of `results_synthesis/output.py` (`NOTES`): gross potential, fleet coverage (L-314), road and cost conventions (L-054, L-218, L-316). A table that does not use the variable carries no note.
4. A value that is not evaluable or not comparable is shown as `--`, never as zero or as a negative result.
5. No licence is claimed beyond what `THIRD_PARTY_NOTICES.md` records. Its licence review is closed (2026-12-21): the terms are the producers' texts where they were read and the owner's decision where they were not, each entry says which.
6. Restricted data (WDPA, GADM, FABDEM, the CC BY-NC part of GEM) and any file reproducing them cell by cell never enter a public directory, Git or a deposit. A map or figure derived from them may be published with attribution.

## Rules

- No external publication, release, DOI, deposit or submission is made without the author's express authorization for that act.
- Software metadata: the version and date of `CITATION.cff` are set at the release, not before.
- Table values may change in later runs; the CSV and the provenance keep the full precision, the `.tex` is a presentation.
