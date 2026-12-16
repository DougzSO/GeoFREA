# Amendment `prereg-v2-a3` of the pre-registration `prereg-v2` (post-round)

| Field | Value |
|---|---|
| Status | Prepared 2026-12-16 (DEC-160); the tag is created only after the artifacts of the round are verified, no scientific phase is shown to need a rerun, the digest is computed and CI is green. Record of the tag and digest: section 5. |
| Nature | **Post-round** adjustment of the conformity contract of the finalizer with a limitation that already existed (DEC-122, D-M1-013, L-276). It was not registered before the analysis of the round and is not presented as if it had been. |
| Amends | `prereg-v2-a2` (never moved or replaced) |
| Methodology | `docs/METHODOLOGY.md` 12.2.0 (M-F7-13a) |

## 1. What is clarified

Hydro applicability by country: BRA evaluable; PRT and IND `not_evaluable` (`no_registered_association_limit`) in v2, no limit transferred; the execution of `hydrology_forcing` (context, delta of discharge by cell) is distinct from the evaluation of the exposure of the hydro fleet; solar and wind are evaluated in the three countries. The finalizer checks the matrix by country and refuses an absence not proven by `fleet_risk_coverage`, `fleet_risk_components` and the F7 hypothesis states.

## 2. What it does not change

No formula, datum, parameter, scenario, algorithm or hypothesis (H1 to H5). No hydro association is created (the pilot classes of the audit of 2026-12-16 are not associations). No energy conversion of hydro.

## 3. Calculations and conformity

The calculations of the round of 2026-12-15 were produced under `prereg-v2-a2` (run id `bfaed4a9…`, commit `1deeac6`); their manifests are not rewritten. Their conformity is re-evaluated under `prereg-v2-a3` by the finalizer only, if the audit of the manifests shows that every phase, input, artifact and scientific fingerprint is unchanged (exception of the owner to DEC-155, 2026-12-16).

## 4. Roadmap v3

Hydro evaluation in PRT and IND: sources CEA (list of stations and Review), APA/CNPGB (dams and reservoirs) with verified licences; a rule of association by evidence; a rule for shared dams; a rule for the 0.5 degree `dis` cell (L-313).

## 5. Record

To be filled when the tag exists.
