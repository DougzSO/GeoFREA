# STATUS.md: GeoFREA

The only manual source of operational state: milestones, phases, country runs, regression and the COMMAND 308 execution matrix. It replaces the former progress file; the history is in git. It does not replace any scientific document: the method is `docs/METHODOLOGY.md`, open items are `docs/OPEN_QUESTIONS.md`, limits are `docs/LIMITATIONS.md`.

Last updated: 2026-12-04. Methodology version: 3.0.1. Current milestone: V2-0.

Four things are kept apart and never inferred from one another: code implementation, methodological conformance, run result, scientific validation (plus the owner's authorization). A `.ok` marker is a run result; alone it does not make a phase conformant.

Vocabulary: `docs/CONVENTIONS.md` (Status vocabulary). Updated by the sync cycle in `docs/DOC_SYNC_POLICY.md`.

## Milestones

| Id | Title | Status |
|---|---|---|
| V2-0 | Audit, cleanup and retirement of v1 records (COMMANDS 301 to 304) | in_progress |
| V2-1 | ISIMIP3b acquisition integrated (305); v1-only code removed (306) | in_progress |
| V2-2 | Design commands and code of M1, M2 and M3 | not_started |
| V2-3 | Publication layer and map standard (commands 216 to 223, adapted) | not_started |
| V2-4 | prereg-v2 | not_started |
| V2-5 | Single run in the three countries and comparison with v1.1 | not_started |

## Phases

| Id | Module | Status | Record | Summary |
|---|---|---|---|---|
| core | core | built_pending_conformance | `docs/phases/core.md` | Orchestration, manifest, fingerprints, configuration and shared utilities; kept from v1. v1-only decision modules removed. Outputs in one folder per phase (A-08); real data not rerun. |
| F1 | data_acquisition | built_pending_conformance | `docs/phases/F1_data_acquisition.md` | Kept. The ISIMIP3b acquisition adapted from CRAEI enters at COMMAND 305; the CMIP6 fetcher is still in the tree. |
| F1b | data_quality_audit | built_pending_conformance | `docs/phases/F1b_data_quality_audit.md` | Kept; sanity ranges of the ISIMIP3b variables enter at COMMAND 305. Report in tables/audit.txt. |
| F2a | grid_alignment | conformant | `docs/phases/F2a_grid_alignment.md` | Kept as in v1.1. |
| F2b | siting_layers | built_pending_conformance | `docs/phases/F2b_siting_layers.md` | Kept as in v1.1. |
| F3 | land_eligibility | built_pending_conformance | `docs/phases/F3_land_eligibility.md` | Kept as in v1.1. |
| F4 | climate_forcing | rework_required | `docs/phases/F4_climate_forcing.md` | Rebuilt for v2: five ISIMIP3b models, relative runoff change of four hydrological models. The v1 code reads CMIP6. |
| F5 | technical_potential | conformant | `docs/phases/F5_technical_potential.md` | Kept; reads the members of the rebuilt F4. |
| F6 | lcoe_modeling | rework_required | `docs/phases/F6_lcoe_modeling.md` | Kernel and cost ranges kept; the draw machinery (Latin hypercube, 4000 draws) is still in the code. |
| F7 | climate_evaluation | not_started | `docs/phases/F7_climate_evaluation.md` | Rebuilt for v2: 15 members with nominal parameters. The v1 code (regret, satisficing, PRIM) is removed. |
| F7b | external_validation | conformant | `docs/phases/F7b_external_validation.md` | Kept; GEM validation, separate from the use of GEM as input of M1. |
| F8 | results_synthesis | rework_required | `docs/phases/F8_results_synthesis.md` | Synthesis kept; v1 tables and figures removed; the outputs of M1 to M3 and F7 still to enter. |
| M1 | fleet_risk | not_started | none yet | Awaiting the design command: function from relative discharge change to hydro generation, and its source (OQ-119). |
| M2 | supply_gap | not_started | none yet | Awaiting the design command (OQ-121). |
| M3 | adaptive_expansion | not_started | none yet | Awaiting the design command (OQ-122). |

## Country runs

Run status describes the execution only (`ran_with_issues`: the last run logged a warning, an error or an alert from that phase). Source quality and research questions live in `docs/LIMITATIONS.md` and `docs/OPEN_QUESTIONS.md`.

| Phase | BRA | PRT | IND | ZZZ |
|---|---|---|---|---|
| F1 | ran_clean | ran_clean | ran_clean | ran_clean |
| F1b | ran_clean | ran_clean | ran_clean | ran_clean |
| F2a | ran_clean | ran_clean | ran_clean | ran_with_issues |
| F2b | ran_clean | ran_clean | ran_clean | ran_clean |
| F3 | ran_clean | ran_clean | ran_clean | ran_clean |
| F4 | ran_clean | ran_clean | ran_clean | ran_clean |
| F5 | ran_clean | ran_clean | ran_clean | ran_with_issues |
| F6 | ran_clean | ran_clean | ran_clean | ran_clean |
| F7 | not_run | not_run | not_run | not_run |
| F7b | ran_clean | ran_clean | ran_clean | ran_with_issues |
| F8 | ran_clean | ran_clean | ran_clean | n/a |

These are the states recorded at the migration from the former progress file; the COMMAND 308 reruns below do not change them until the owner accepts the round.

## Regression

Workflow `.github/workflows/regression.yml`; fixtures `tests/fixtures/v01/zzz.npz`: V-01 fixtures on the ZZZ country, in the repository, no external download; refrozen only with the author's authorization.

## COMMAND 308 execution

Execution is in an external shell, outside the repository; its evidence is brought in with `doc_sync.py ingest-external`. This section is the repository's record of it.

| Country | Scale | Status |
|---|---|---|
| PRT | 0p05deg | Completed; `.ok` confirmed |
| PRT | 0p1deg | Completed; `.ok` confirmed |
| IND | 0p05deg | Completed; `.ok` confirmed |
| IND | 0p1deg | Completed; `.ok` confirmed |
| BRA | 0p05deg | Completed; `.ok` confirmed |
| BRA | 0p1deg | Completed; `.ok` confirmed |

- PRT: classes (i), (iv) and (v) of the expected differences were accepted by the owner. Evidence: the preflight report and the CSVs of action 6 (external execution folder, not in the repository).
- IND 0p05deg: 14 phases `success`, `.ok` at 2026-12-02T18:45:11. Action 6: 277 keys (123 equal, 10 different, 138 only_old, 6 phase_not_run, 0 only_new); the 10 different are 9 summaries (class i) and `forcing_masked` (class iv), the only_old are the four legacy phases (class v). Evidence preserved with SHA-256 in `docs/evidence/execution/308-IND-0p05deg/` (the `.ok` and the action 6 CSV); the release file `IND_liberado.txt` is the owner's and is pending.
- IND 0p1deg: 10 phases `success`, `.ok` at 2026-12-03T17:01, exit 0, no power event and no change in raw/. Action 6: 193 keys (104 equal, 5 different, 84 only_old, 0 only_new); the 5 different are summaries (class i), the only_old are the four legacy phases (class v). Evidence in `docs/evidence/execution/308-IND-0p1deg/`. Both IND scales are complete; `IND_liberado.txt` is the owner's and is pending.
- BRA 0p05deg: 14 phases `success`, `.ok` at 2026-12-04T00:44, exit 0, started 2026-12-03T17:13 (about 7.5 h; `grid_alignment` 20,930 s, with waits for free memory), no power event, `raw/` changed only in the authorized GADM mainland files. Action 6: 315 keys (122 equal, 9 different, 178 only_old, 6 phase_not_run, 0 only_new); the 9 different are summaries (class i), the only_old are the four legacy phases (class v). Evidence in `docs/evidence/execution/308-BRA-0p05deg/`. `IND_liberado.txt` issued by the owner's order on 2026-12-03.
- BRA 0p1deg: `.ok` at 2026-12-04T08:29, exit 0, started 2026-12-04T07:50 (about 39 min), 0 tracebacks, 0 errors, 3 warnings (ERA5 gust native-cell distance; access road not billed for solar and wind). Action 6: 231 keys (102 equal, 5 different, 124 only_old, 0 only_new); the 5 different are summaries (class i), the only_old are `robustness_analysis` (121) and `sample_size_convergence` (3), legacy phases (class v). Evidence in `docs/evidence/execution/308-BRA-0p1deg/`. A power event and a change in `raw/` were not checked in this record.
- BRA action 6, owner acceptance (2026-12-04): both scales accepted by class only. 0p05deg: 9 different summaries (class i), 178 only_old in four legacy phases (class v), 6 phase_not_run (`external_validation`, `results_synthesis`, not rerun by decision D-7), 0 only_new. 0p1deg as above. Acceptance of the classes is not integral equality between the runs. No new or unexplained difference.
- Dependency of each scale on the previous one: IND 0p1deg on IND 0p05deg; BRA 0p05deg on the release of IND and the owner's explicit authorization; BRA 0p1deg on BRA 0p05deg.
- Prerequisites for IND: at least 1.5 GB of free RAM (owner decision, 2026-12-02) and the Protected Planet API key present in the environment or in `.env`.
- Prerequisites for BRA: the owner's explicit authorization, 0.6 GB free (owner decision, 2026-12-04; 1.5 GB on 2026-12-03), `GEOFREA_MEMORY_CAPS=0`, and the release of IND.
- The 1.11 GB RAM measurement is historical (2026-12-02), never a current condition: free RAM is measured before each execution.
- Not modified by this record: `.ok`, `.divergencia`, `*_liberado.txt`, manifests and evidence of the execution.

## CI verification

Last verification of the CI on `main`. The evidence is bound to the commit listed; it is never extended to a later HEAD.

| Commit | Date | Regression | Synthetic fixture (ZZZ) | Unit tests and lint |
|---|---|---|---|---|
| `ed54d72` | 2026-12-02 | success | success | success |

## Documentation sync hooks

The hook wrapper writes `.claude/doc-sync-events.jsonl` (local, untracked) at every `SessionStart` and `Stop`. `Stop` and `SessionStart` observed (2026-12-02): log lines written by a natural end of turn and by the opening of a new session, with no manual run of the wrapper. Both hooks are proved to be invoked by Claude Code with the current settings. Policy: `docs/DOC_SYNC_POLICY.md`.

## References

Open questions: `docs/OPEN_QUESTIONS.md` (blockers: OQ-119 M1, OQ-121 M2, OQ-122 M3). Limitations: `docs/LIMITATIONS.md`. Decisions: `docs/DECISIONS.md`. Index: `docs/README.md`.
