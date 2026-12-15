# Amendment `prereg-v2-a2` of the pre-registration `prereg-v2`

| Field | Value |
|---|---|
| Status | Authorized by the owner on 2026-12-15 (DEC-159). Annotated tag `prereg-v2-a2` on commit `b382b097d71d91fda329cfbcb1ea50902bd8304c`. |
| Amends | `docs/prereg/prereg-v2.md`, after `prereg-v2-a1` (`docs/prereg/prereg-v2-a1.md`); neither tag is moved or replaced |
| Methodology | `docs/METHODOLOGY.md` 12.1.0, unchanged |
| Pre-registered subset | version 7 (M-F7-13), recomputed |

## 1. What is amended

Technical only: `adaptive_expansion/pipeline.py` processes the atoms in blocks per (land scenario, member), builds `atom_id` per block and computes its digests by chunks (D-M3-009). It does not copy or change any value, formula, selection, threshold or output row; tables and digests equal those of the former computation.

## 2. What it does not change

No hypothesis, rule, threshold, scenario, member, country, window, cost or parameter of `prereg-v2` or `prereg-v2-a1`. No official result existed when it was decided. The official invocation is the one of DEC-157; F8 stays outside the round.

## 3. Record

CI of `b382b09`: Regression, Synthetic fixture (ZZZ) and Unit tests and lint, all success. Digest of subset version 7, computed after the full read of the pinned inputs:

| Item | Digest |
|---|---|
| aggregate | `986b9faef306937d5bc74bd2c976ac49b2607057140b22707b796c1c650e79f1` |
| BRA | `c6a05191b1ad01a4a5d4890924ccaaa566c4fdf0c3a50ccc50bd6a2343f03adc` |
| IND | `37f96a240ea9d317c6eb4552e05788bdf39344c106a564e2fff4011260e1dd50` |
| PRT | `380676933fcad757b76e9c49b61a5a24803dbd3d801a2f6b7076672d398c4c31` |
