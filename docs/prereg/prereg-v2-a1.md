# Amendment `prereg-v2-a1` of the pre-registration `prereg-v2`

| Field | Value |
|---|---|
| Status | Authorized by the owner on 2026-12-15 (DEC-158). Registered in the annotated tag `prereg-v2-a1` on commit `0a61778b874fc2b921585dec282936067f504323` (section 5). |
| Amends | `docs/prereg/prereg-v2.md` (tag `prereg-v2`, commit `53e72fc38e33b26b23fc5fb05ba26454d0874cd5`, never moved or replaced) |
| Methodology | `docs/METHODOLOGY.md` 12.1.0, unchanged |
| Pre-registered subset | version 7 (M-F7-13), recomputed |

## 1. What is amended

One technical deviation, found in the first official round (2026-12-15) before any official result existed: `adaptive_expansion/pipeline.py:_h5_rows` wrote a component named `radiation_temperature` (and, without the climate factors, a component named `not_evaluable`) in place of the climatic components of the contract when a technology had no selected atom in a member. F7 refused PRT (`H5.CH`: 8 members instead of 15). OQ-141 holds the diagnosis; D-M3-008 and DEC-158 record the correction.

The correction: `m3_h5` always holds, for each technology, member, fleet scenario, rule and stage, the components `radiation_log_share` and `temperature_log_share` (solar) or `mean_ln_delta_wind` and `mean_dt_k` (wind). With no selected atom the value is null and the status `no_selection`; with the factors absent or unusable the value is null and the status `not_evaluable`. No value, formula, selection or threshold is changed, and none is added. F7 is unchanged.

## 2. What the amendment does not change

- No hypothesis, decision rule, threshold, scenario, member, country, window, cost or parameter of `prereg-v2`.
- No result: the round of 2026-12-15 produced no official product (`official_round.complete: false`), and no result was read before the correction was decided.
- The registered text of sections 1 to 11 and 12 of `prereg-v2.md` stands; the official invocation is the one of DEC-157, and F8 stays outside the round.

## 3. Hypotheses and results that can be affected

Only H5: its rows that were not evaluable change name and state; its calculable rows are identical. The tables H1 to H4, F5, M1 and M2 are not read differently. The fingerprint of `adaptive_expansion` changes, so does that of every phase that requires it (`climate_evaluation`), and with them the keys `code:adaptive_expansion`, `code:wiring` or `code:generator` of the digest that read the changed modules (`core/preregistration.py` and `scripts/maintenance/preregistration_digest.py` carry the amendment mechanism, DEC-158).

## 4. Procedure

The tag `prereg-v2-a1` is a new annotated tag. While it exists, `core/preregistration.py:resolve_tag_name` makes the highest `prereg-v2-a<N>` the registration read by the guard of the decision phases, the official finalizer and `preregistration_digest.py --check`; `prereg-v2` stays in the repository as the first registration. A change of a selector after `prereg-v2-a1` is a new deviation that needs the owner's verdict.

## 5. Record

Annotated tag `prereg-v2-a1` on commit `0a61778b874fc2b921585dec282936067f504323` (CI of that SHA: Regression, Synthetic fixture (ZZZ) and Unit tests and lint, all success). Digest of subset version 7, computed after the full read of the pinned inputs of the three countries:

| Item | Digest |
|---|---|
| aggregate | `df21306bb7a25d8b2b8442172e8e395cc7c489b78bf6075af848afc1f11d1a55` |
| BRA | `2a9f33a8d21ba2e53f0a3705b4387aa087c08950eb09fa0bb80d387be5874766` |
| IND | `86c63fe62a59f8f3040a904b0f2ce38b5de2918cb210fb41ec98eb51ad12e51a` |
| PRT | `982c9b06ccbcaed65c0c64fbb8bb921331165b1cf830b676db07a9e5442c5a19` |

Against `prereg-v2`, 6 of the 246 keys differ and no other: `code:adaptive_expansion` and `code:generator` in each of BRA, IND and PRT. The aggregate of `prereg-v2` was `2af14543d6d7456b80d113946a2b53179cb7e34576d09cb390145724ef64cf9b`.
