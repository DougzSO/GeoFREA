# OQ-128 development pilots: spatial nulls for the regional coherence R of H1

> Screening before DEC-117: the regions are the GEM `subnational_unit` labels. The power analysis and the Arthur null for Portugal (partial) were repeated with GADM level-1 regions in `docs/evidence/m1_screening_gadm/`; the other pilots here were not repeated. This directory is kept as it was.

> Classification (DEC-119): pre-DEC-117 historical evidence of development (Brazilian dev/val pilots, Arthur for Brazil and India, Brazilian k-nearest pilot; none repeated with GADM). It does not validate any method quantitatively for the GADM partition and is not used to compute a p-value or decide H1.

Status: development pilots on synthetic fields over the BRA fleet geometry (165 cells, 24 regions). Not validation, not evidence for H1. Nothing here changes M-F7-14, OQ-128 or any registered parameter.

- `null_dev_BRA.csv`: type I rate per method and development scenario (300 replications, B = 499, seed stream `dev`), exact 95% intervals.
- `alt_dev_BRA.csv`: power for regional effects (0.25, 0.5, 1.0 SD of the background) independent of, collinear with and half aligned with the trend, on a stationary and a trend-plus-variance background; `trend_share_removed` is the exact share of the true effect that the detrending step absorbs.
- `null_val_BRA.csv`: out-of-sample generators V1-V6 (200 replications, B = 499, seed stream `val`, only the two leading variants; run once, no reselection).
- Scripts: `scripts/synthetic/m1_spatial_null.py`, `scripts/synthetic/m1_spatial_null_pilot.py`.
- Reading limits: the intervals of 200-300 replications are about +-3 percentage points wide, so no variant can be shown to sit inside 3-7% yet.

## Arthur (constant Moran's I) screening pilot

- `arthur_null_<ISO>_queen.csv`, `arthur_diag_<ISO>_queen.csv`, `arthur_alt_<ISO>_queen.csv` (BRA, IND, PRT): 50 replications per core scenario (20 per autocorrelation level L1-L4), B = 199, stream 4, queen contiguity on the valid 0.5-degree cells. `arthur_*_BRA_knn5.csv`: k-nearest-neighbour weights (not in the paper), 30 replications, sensitivity only.
- Screening only: 50 replications do not demonstrate type I control; they show gross failures. Implementation and deviations from the paper: header of `scripts/synthetic/m1_arthur_null.py`.
