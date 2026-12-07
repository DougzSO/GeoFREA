# V-07 scale comparison (0.1 versus 0.05 degrees)

- Date: 2026-12-07, HEAD `a839c95`. Script: `scripts/audit/v07_scale_comparison.py` (reads the existing `__0p1` and `__0p05` outputs of F5 and F6; writes nothing outside this folder).
- `v07_scale_comparison.csv`: F5 aggregates and F6 supply-curve statistics per country, technology, scenario and member, with both scales and the absolute and relative differences (3,672 rows). `v07_summary_by_statistic.csv`: median, minimum and maximum of the differences per statistic.
- Result: relative differences are of the order of 1e-6 to 1e-4. One exception: IND wind central eligible area differs by 1.6 km2 (571,980.06 against 571,981.65; 2.8e-6) in 31 member rows; the cause was not investigated (L-268). No acceptance threshold for V-07 is defined in METHODOLOGY, so no PASS or FAIL is declared: the figures are reported.
