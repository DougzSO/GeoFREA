# Amendment `prereg-v2-a1` of the pre-registration `prereg-v2`

| Field | Value |
|---|---|
| Status | Authorized by the owner on 2026-12-15 (DEC-158). The annotated tag, its commit and the digest are recorded at the end of this file after they exist. |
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

To be filled after the tag exists: commit of the tag, aggregate digest and digest of each country (see the message of the tag).
