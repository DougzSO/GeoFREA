# STATUS.md: GeoFREA

The only manual source of operational state: milestones, phases, country runs, regression and the COMMAND 308 execution matrix. It replaces the former progress file; the history is in git. It does not replace any scientific document: the method is `docs/METHODOLOGY.md`, open items are `docs/OPEN_QUESTIONS.md`, limits are `docs/LIMITATIONS.md`.

Last updated: 2027-01-01. Methodology version: 12.3.0. Current milestone: V3-P (Platform).

Four things are kept apart and never inferred from one another: code implementation, methodological conformance, run result, scientific validation (plus the owner's authorization). A `.ok` marker is a run result; alone it does not make a phase conformant.

Vocabulary: `docs/CONVENTIONS.md` (Status vocabulary). Updated by the sync cycle in `docs/DOC_SYNC_POLICY.md`.

## Milestones

| Id | Title | Status |
|---|---|---|
| V2-0 | Audit, cleanup and retirement of v1 records (COMMANDS 301 to 304) | complete |
| V2-1 | ISIMIP3b acquisition integrated (305); v1-only code removed (306) | complete |
| V2-2 | Design commands and code of M1, M2 and M3 | complete |
| V2-3 | Publication layer and map standard (commands 216 to 223, adapted) | complete |
| V2-4 | prereg-v2 | complete |
| V2-5 | Single run in the three countries and comparison with v1.1 | complete |
| V3-P | Platform: public static site that reads the frozen official round; plan, decisions and command checklist in `docs/V3_PLAN.md`; V3-01 to V3-04, V3-08 and gate G1 done (DEC-173, DEC-174), early preview V3-09P online at dougzso.github.io/geofrea-platform (DEC-168 to DEC-171), G1 open | in_progress |

Closing criterion of V2-0 and V2-1 (declared by Douglas, 2026-12-07): items 301 to 306 committed, CI green, documentation synchronized.

Closing criterion of V2-2, V2-3 and V2-5 (Douglas's authorization to update the states, 2026-12-21): V2-2, code of M1, M2 and M3 committed and run in the three countries in the official round (manifests `success`); V2-3, licence record closed, map standard and F8 figures committed, CI green. V2-5 (declared by Douglas, 2026-12-21): the official round ran in the three countries and F8 published from it; the comparison with v1.1 is waived.

V2 declared finished by Douglas, 2026-12-21: milestones V2-0 to V2-5 are `complete`, every phase is `conformant`, the official round (`20261216T023657Z-699973b1`, tag `prereg-v2-a3`) ran in BRA, PRT and IND, and F8 published from it. Licence terms of the sources are recorded in `THIRD_PARTY_NOTICES.md`; those of the sources the owner summarised (Global Solar Atlas, Copernicus DEM, ONS, EPE, ANEEL, DNIT) were not read on the producers' pages. Scientific validation of the results is not asserted by this declaration.

## Phases

| Id | Module | Status | Record | Summary |
|---|---|---|---|---|
| core | core | conformant | `docs/phases/core.md` | Orchestration, manifest, fingerprints, configuration and shared utilities; kept from v1. v1-only decision modules removed. Outputs in one folder per phase (A-08); A-07 and A-13 closed by tests (2026-12-21). |
| F1 | data_acquisition | conformant | `docs/phases/F1_data_acquisition.md` | Kept. The ISIMIP3b acquisition adapted from CRAEI enters at COMMAND 305; the CMIP6 fetcher is still in the tree. |
| F1b | data_quality_audit | conformant | `docs/phases/F1b_data_quality_audit.md` | Kept; sanity ranges of the ISIMIP3b variables enter at COMMAND 305. Report in tables/audit.txt. |
| F2a | grid_alignment | conformant | `docs/phases/F2a_grid_alignment.md` | Kept as in v1.1. |
| F2b | siting_layers | conformant | `docs/phases/F2b_siting_layers.md` | Kept as in v1.1. |
| F3 | land_eligibility | conformant | `docs/phases/F3_land_eligibility.md` | Kept as in v1.1. |
| F4 | climate_forcing | conformant | `docs/phases/F4_climate_forcing.md` | ISIMIP3b chain is the chain of record and runs in the orchestrator; sibling phase `hydrology_forcing` (`delta_dis`); regenerated in the official round in BRA, PRT and IND (DEC-164). |
| F5 | technical_potential | conformant | `docs/phases/F5_technical_potential.md` | Kept; reads the members of the rebuilt F4. |
| F6 | lcoe_modeling | conformant | `docs/phases/F6_lcoe_modeling.md` | Deterministic cost scenarios (S00 to S16), envelope with monotonicity check, swings (M-F6-13, DEC-120); no draws; ran in the official round; OQ-131 closed with scope limitation (L-316). |
| F7 | climate_evaluation | conformant | `docs/phases/F7_climate_evaluation.md` | Synthesis by member (DEC-152); official round run in BRA, PRT and IND under `prereg-v2-a3` (DEC-164); conformant by owner verdict 2026-12-21. |
| F7b | external_validation | conformant | `docs/phases/F7b_external_validation.md` | Kept; GEM validation, separate from the use of GEM as input of M1. |
| F8 | results_synthesis | conformant | `docs/phases/F8_results_synthesis.md` | Official-gated synthesis from the V2-5 round (DEC-164); run 10 of 2026-12-21 done, official T-R3 on a common scale per technology (D-F8-028); wrapper excludes drawing phases (D-F8-027). |
| M1 | fleet_risk | conformant | `docs/phases/M1_fleet_risk.md` | Three components (hydro, solar, wind), H1/H2 per technology (METHODOLOGY 7.0.0); official round run in the three countries (DEC-164); conformant by owner verdict 2026-12-21; H1 exploratory; region = GADM level 1. |
| M2 | supply_gap | conformant | `docs/phases/M2_supply_gap.md` | Reference energy and variation of solar and wind, nested scenarios F0 to F3, supply-only counterfactual demand; hydro separate; official round run in the three countries (DEC-164); conformant by owner verdict 2026-12-21. |
| M3 | adaptive_expansion | conformant | `docs/phases/M3_adaptive_expansion.md` | B0 and I portfolios, P0 and P1, rho, H4-B, H5, fleet overlap and `C_m` of H3 (DEC-130 to DEC-144); official round run in the three countries (DEC-164); conformant by owner verdict 2026-12-21. |

Hypothesis documentation (M-F7-15, DEC-115): each hypothesis H1 to H5 has its own scientific text in `docs/thesis/hypotheses/` (`H<n>_methodology.tex` and `H<n>_results_discussion.tex`, kept separate), written from the code and the evidence; results not yet produced stay as placeholders until the run after `prereg-v2`; statistical limitations are stated. All five are written from `hypothesis_template.tex`: H1 exploratory in v2 (no confirmatory inference); H2 to H5 carry explicit placeholders where a rule or a result does not exist yet.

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
| F7 | ran_clean | ran_clean | ran_clean | not_run |
| F7b | ran_clean | ran_clean | ran_clean | ran_with_issues |
| F8 | ran_clean | ran_clean | ran_clean | n/a |

These are the states recorded at the migration from the former progress file; the COMMAND 308 reruns below do not change them until the owner accepts the round.

## Regression

Workflow `.github/workflows/regression.yml`; fixtures `tests/fixtures/v01/zzz.npz`: V-01 fixtures on the ZZZ country, in the repository, no external download; refrozen only with the author's authorization.

F6 scenarios (COMMAND 309, DEC-120), checked 2026-12-10 on the DEC-110 inputs (outputs read, nothing written to the data directory): 28 output hashes and 5 F4 v2 input hashes per country match the manifests (reference a839c95, dirty tree), 57 PASS and 0 FAIL in each validation JSON; the new F6 reproduces `lcoe_nominal`, the supply curves and the restrictive and permissive tables of BRA, PRT and IND with a relative difference of at most 5e-16 (L-280). `--plan` against HEAD: only `lcoe_modeling` (configuration) and `lcoe_maps` (code) change fingerprint; F1 to F5, `overview` and `fleet_risk` are unchanged. Local suite: 2,804 passed, 2 skipped (three failures of the first run fixed and rerun); hand validation 25 of 25 (wind) and 23 of 23 (solar).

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
- Action 7 (figures: all, 0p05deg only, D-11), closed 2026-12-04, state `COMPLETE_WITH_ACCEPTED_LIMITATION`; marker `estado/acao7.COMPLETE` created (owner authorization); it does not release running actions 8, 9 or 10. PRT, IND and BRA: `climate_maps`, `overview`, `potential_maps`, `lcoe_maps` `success` (run 11:19 to 11:46, exit 0, figures commit `011acbe`). Individual PNGs: 105 current per country (45, 22, 22, 16), all listed by the manifest, verified (existence, SHA-256, size, PNG metadata); 22 historical PNGs per country (Oct and Nov) stay in `overview/figures/`, not counted, not archived. Old 127-image sheets preserved; new paginated sheets (5 per country, at most 24 images, 105/105 coverage, tiles pixel-identical to their sources). Owner visual review: ACCEPTED. Automated overlap check: tool `scripts/audit/text_overlap_audit.py`, 10 synthetic tests passed; on the 315 final PNGs the result is INCONCLUSIVE (a PNG holds no text geometry and no renderer sidecar exists), not PASS; the limitation is accepted by the owner. No graphic correction, no PNG regenerated.
- Outputs inventory and A-08 proposal (read-only, nothing moved): 2,933 files, 18.6 GB, SHA-256 of each; inventory CSVs (PNG and outputs) in `docs/evidence/execution/308-action7/`; the proposal, the overlap report and the sheets stay in the external folder `_notas_geofrea/v2/308/acao7/fechamento_20261204/` (hashes in `estado/acao7.status.json`). Physical reorganization is a separate pending task; `*__0p1deg` folders are legacy layout, not obsolete.
- Action 8 (coherence audit, read-only), 2026-12-04: the prepared `acao8.ps1` read only 6 tables (it assumed `<phase>/tables/` and a `__0p1` file suffix; the real layout is recursive, with `<phase>__0p1deg` folders), so its first `acao8.DONE` was superseded by a corrected audit (`acao8_coerencia_v2.py`): 1,240 tables (BRA 296+168, IND 264+128, PRT 256+128 for 0p05deg+0p1deg), 0 unreadable, 0 column mismatches between countries or scales. 384 alerts, all classified: 362 DEFERRED_POST308 (`robustness_analysis`, `exploratory_analysis`), 8 LEGITIMATE (`forcing_masked` empty in IND and PRT: no masked wind cell-members), 3 EXPECTED_BY_SCHEMA (`published_value` null), 9 `sensitivity_above3000m` alerts of IND (first classed EXPECTED_UNVERIFIED; verified cell by cell afterwards, see the Action 10 item), 2 FALSE_POSITIVE (F1b regex on polygon-validity statistics). Equal column names are not evidence of equal units; no numeric harmonization was done. Evidence: `docs/evidence/execution/308-action8/`.
- Action 9 (archiving), 2026-12-04, owner-authorized: plan `plano_20261204_141832_v2` (plan SHA-256 `EA09B138...2EE6`), 2,223 files, 5.06 GB, 0 problems. 1,622 rule b to `GeoFREA_data/reference_v1_1/` (root fixed by the target structure in `vereditos_303_305.md` section 4; the folder did not exist), 524 rule c and 18 rule e to `_arquivo_GeoFREA/v1/data/`, 59 official notes outside `v2/` to `_arquivo_GeoFREA/v1/notas/`. Excluded and kept in place: the 3 live country `manifest.json` (rule c in the 30-11 plan, regenerated by the 308 runs, size differs). Each source was copied to `_backup/acao9_20261204_pre_move/` with SHA-256 verified before the move. After the move: 2,223 of 2,223 destinations match the plan SHA-256, no source remains, backup intact, `MOVED.json` (2,223 entries, SHA-256 `4d9e14b1...4449`) and rollback script (2,223 lines; template tested in a sandbox, not run on real data). No code reads the moved paths. Evidence: `docs/evidence/execution/308-action9/`; the full `MOVED.json`, the rollback and `estado/acao9.DONE` are in `_notas_geofrea/v2/308/`.
- Post-308 work (2026-12-04, commit 92e3864). Done: (G1) `docs/phases/F5_technical_potential.md`: D-F5-020 now says the altitude-sensitivity rows exist only for a technology that declares `elevation_max_m.sensitivity`, none does, and D-F5-027 no longer lists `sensitivity_above3000m`; the code and its tests (generic OQ-058 mechanism), D-F5-025 and the Action 8 and 10 evidence are kept. (G3) The legacy folders `audit/`, `unattended/`, `robustness_analysis/`, `robustness_analysis__0p1deg/` and `exploratory_analysis/` of BRA, IND and PRT held 0 files after Action 9 and had no producer in `src` or `main.py` (v1 phases removed, DECISIONS; `run_unattended.ps1` creates `unattended/<stamp>` itself when a round runs); the 15 empty folders were removed (`docs/evidence/execution/post308-legacy-dirs.csv`); the six `--plan` of 0p05deg stay 10 `resume`, 0 `execute`, 0 `stale`.
- Post-308 owner decisions (2026-12-04, DEC-106): (a) OQ-118: the window 2071-2100 enters the `climate_maps` at 0.05 degrees only (D-11 unchanged), nowhere else; METHODOLOGY 3.1.0 (S-05), CLAUDE.md scope line and OPEN_QUESTIONS updated; the `--plan` of the six country-scales are unchanged after the version bump (0p05deg: 10 `resume`; 0p1deg: 8 `resume` and 2 `execute` by D-11; 0 `stale`). Inputs checked: `rsds`, `tas`, `sfcwind` exist on disk only for 1991-2014 and 2041-2070 (decade blocks, 45 files per block and country); 2071-2100 is NOT on disk, so no map was regenerated and nothing was invented; the discharge covers 2100 but F4 has no 2071-2100 path. Pending: the ISIMIP acquisition (a download, needs the owner's explicit order; about 8.6 GB for BRA by the size of the present blocks) and the F4 extension. (b) Outputs: active outputs keep their canonical paths, no mass move of the 2,933 files; the archive tree is `_archive/<ISO>/<scale>/<phase>/<run_id>/` with one movement manifest per batch; removal only with the five conditions of DEC-106. Applied: the 66 historical PNGs of `overview/figures/` (Oct and Nov, 22 per country) are not in any manifest and no code, test or thesis file reads them (four names appear only as test strings), but the superseding map of each is not proved, so they stay in place, classed INCONCLUSIVE; no batch was moved and nothing was removed beyond the 15 empty folders. The 2,223 files archived by Action 9 are already outside the active tree. Not started: text-box sidecars and the render-time overlap test. Suite after these changes (1 process): 2,577 passed, 1 failed, 2 skipped (44 min); the failure was the documentation lint test (the OQ-118 status value `decided, inputs pending` is not in the vocabulary); fixed to `research_in_progress`, `lint_docs` 0 failures and the test rerun green (26 passed); no code under `src` changed, so the synthetic end-to-end test and the hand validators of CLAUDE.md were not required.
- Action 10 (final proof), 2026-12-04, HEAD `011acbe`, 1 worker (0.94 GB free RAM; no foreign process stopped), records in `_notas_geofrea/v2/308/acao10/20261204_143027/`. Proof P: the six `--plan` runs exit 0; 0p05deg of PRT, IND and BRA: 10 `resume`, 0 `execute`, 0 `stale`; 0p1deg: 8 `resume` and 2 `execute` (`climate_maps`, `overview`, no manifest entry by D-11), nothing re-executes a completed phase. Synthetic ZZZ end-to-end and the wind and solar hand validators passed. First full suite: 2,575 passed, 3 failed, 2 skipped; the 3 failures were stale tests, not regressions (two expected texts of the STATUS tests predated the owner RAM decisions and the completed matrix; one expected `figures: summary` after commit `011acbe` set `all`); minimal fix of those tests. `lint_docs` and `doc_sync validate` exit 0.
- Action 10, closure (2026-12-04, owner-authorized). (1) Manifests: the three `manifest__0p1deg.json` stay archived by owner decision (Action 9, rule c; no rollback); located through `MOVED.json` under `_arquivo_GeoFREA/v1/data/outputs/<ISO>/`; SHA-256 equals the `MOVED.json` hash, the pre-move backup, `manifestos_pre308` and the archived snapshot: BRA, IND, PRT `INTEGRITY_PASS` (`docs/evidence/execution/308-action10/`). (2) `acao10.ps1` now calls `verifica_manifestos.ps1` (locates by `MOVED.json`, compares hashes, writes a 3-row CSV, exits 1 on a missing or divergent record, never an empty success); 6 synthetic cases pass (`verifica_manifestos.tests.ps1`); the old script is kept as `acao10.ps1.bak_20261204`. (3) The 9 IND alerts, individually (`308-action8/acao8_ind_above3000m_verification.csv`): the rationale "config-driven" was wrong, because the current `experiments.yaml` has no altitude sensitivity (`elevation_max_m` only: 2000, 3000, null) and no code writes `sensitivity_above3000m`; the 8 files were v1.1 outputs dated 2026-10-19, archived by Action 9 with matching SHA-256; the count difference (62/70/62) was those files, now equal (54 per country). Class UNEXPECTED, resolved administratively by Action 9; no scientific result changed. The F5 phase record (D-F5-020, D-F5-027) was corrected afterwards, see the post-308 item. (4) Full suite after the fix: 2,578 passed, 0 failed, 2 skipped (the same 2 as before), 47 min, 1 process, 1.38 GB free RAM (`suite_final_summary.txt`). (5) Actions 7 to 9 re-read only: 315 current and 66 historical PNGs match their SHA-256, 15 current and 3 old sheets, Action 8 1,240 tables and 384 alerts, Action 9 2,223 of 2,223 destinations with matching hash and size, no source back, rollback of 2,223 lines. Verdict: COMMAND 308 COMPLETE. Accepted limitations: the automated overlap check of Action 7 is INCONCLUSIVE (owner-accepted); BRA, IND, PRT classes i, iv and v accepted by class, not as integral equality.

## CI verification

Frozen historical record of the CI on `main` up to `459ba09`; each result is bound to the commit listed and never extended to a later HEAD. No new rows are added: the CI of a commit is read per SHA in GitHub Actions and reported at the push, as in `CLAUDE.md` (Commits).

| Commit | Date | Regression | Synthetic fixture (ZZZ) | Unit tests and lint |
|---|---|---|---|---|
| `ed54d72` | 2026-12-02 | success | success | success |
| `8af3384` | 2026-12-02 | success | success | success |
| `92e3864` | 2026-12-04 | success | success | success |
| `2879de9` | 2026-12-04 | success | success | success |
| `205272c` | 2026-12-07 | success | success | failure (the documentary lint: 24 status values of `docs/OPEN_QUESTIONS.md` outside its vocabulary) |
| `f43e0eb` | 2026-12-07 | success | success | success |
| `a052abc` | 2026-12-07 | success | success | success |
| `dab4d54` | 2026-12-07 | success | success | success |
| `3b7ab5e` | 2026-12-07 | success | success | success |
| `3190a51` | 2026-12-07 | success | success | success |
| `3fd2213` | 2026-12-07 | success | success | success |
| `c2ce399` | 2026-12-08 | success | success | success |
| `459ba09` | 2026-12-08 | success | success | success |

## Documentation sync hooks

The hook wrapper writes `.claude/doc-sync-events.jsonl` (local, untracked) at every `SessionStart` and `Stop`. `Stop` and `SessionStart` observed (2026-12-02): log lines written by a natural end of turn and by the opening of a new session, with no manual run of the wrapper. Both hooks are proved to be invoked by Claude Code with the current settings. Policy: `docs/DOC_SYNC_POLICY.md`.

## Pending items of future sessions

Session 2 is closed with its limitations documented (L-274, L-278, DEC-119). Not blocking Session 3A; all must be resolved before Session 7A.

- Session 4B (M1 by technology), closed on the code and documents side: M1 implemented by component with synthetic tests only (DEC-121 to DEC-124, METHODOLOGY 7.0.0). Open: the value verification of the 135 future `dis` products before `prereg-v2` (OQ-133; inventory of the 45 references in `docs/evidence/2015soc_acquisition/future_dis_references.csv`, no download; the 180 `dis` products match their manifests by sha256) and the fleet coverage by the F4 candidate cells (OQ-132). No real run; M2 not started.
- Session 5B (M2), closed on the code and documents side: M2 implemented with synthetic tests only (DEC-125 to DEC-129, METHODOLOGY 8.0.0); OQ-121 resolved. Open: the definition of `low_risk` and the cost premium of H3 (OQ-134, OQ-135), the planned units against the potential and the F5 regional potential (OQ-136), the hydro conversion data (OQ-137) and the official demand context, whose documents were not consulted (OQ-138).
- Session 6B (M3), closed on the code and documents side: M3 implemented with synthetic tests only (DEC-130 to DEC-142, METHODOLOGY 9.0.0). Open: the hazard exposure in M3 (OQ-122), the cost premium and `low_risk` (OQ-134, OQ-135), the net potential (OQ-136), the support criteria (OQ-132). No real run; H3 to H5 are not confirmed by synthetic tests.
- Session 6B.1 (2026-12-13), consolidation: OQ-122, OQ-134, OQ-135, OQ-137 and OQ-138 closed with scope limitation and the overlap part of OQ-136 closed (DEC-143). Open: `C_m` not emitted (OQ-136), fleet coverage to be measured in Session 8B (OQ-132), values of the 135 future `dis` unverified for lack of the 45 references (OQ-133, gate of `prereg-v2`). The `--plan` of `c8d6c9c` and `4af9687` differ only by the new M3 line: `lcoe_modeling` (COMMAND 309 configuration) and `climate_forcing` `refused` (F4 v2 artifact keys) predate M3. Evidence: `docs/evidence/session_6b1/audit.md`.
- Session 6B.2 (2026-12-13): `C_m` of H3 written by M3 with synthetic tests only (DEC-144, METHODOLOGY 10.0.0); the 135 future `dis` equal the official cut-outs of their 45 sources (DEC-145), OQ-133 closed. No real M1, M2 or M3 analysis; next is Session 6C.
- Session 6C (2026-12-13): computational and presentation fingerprints separated (DEC-146, METHODOLOGY 11.0.0); three 0.05 degree manifests rebaselined; no phase run.
- Session 8B, visual products to regenerate: `climate_maps` and `lcoe_maps` of BRA, IND and PRT (the latter after `lcoe_modeling`, with `envlow` and `envhigh` maps). `overview` and `potential_maps` only if the content of an input changes.
- Session 6C closure (2026-12-13): the official climate products and the acquisition manifest are in the pre-registered selectors (DEC-147, L-299). The 0.1 degree manifests stay without rebaseline: no F1 to F7 product at 0.05 degree reads them, so their `land_eligibility` shows a changed code fingerprint.
- Session 6D (2026-12-13): F4 verifies the SHA-256 of the files it consumes (DEC-148, M-F4-08, L-300, OQ-139); CI and fingerprint tests made faster with no test removed. No phase run.
- Pre-7A audit (2026-12-14): pre-registered subset version 5 and input gate of the three climate phases (DEC-149); OQ-139 closed, OQ-140 opened (raw inputs that are not climate files; blocks the digest). No phase run.
- OQ-140, step 6 (2026-12-14, DEC-150): input manifests, integrity gate, `--official` and subset version 6; OQ-140 closed with limitations L-302 to L-307. No phase run, no digest. Full read of the three countries: 2,050 s, peak 219 MB, no file refused.
- Session 7A (closed): H3 to H5 descriptive (DEC-151), L-307, F7, digest v7, hashed lock and draft of `prereg-v2`. Review of the draft (2026-12-14): resume verification tested, official command corrected (`--real-run`), L-311 added. Text and digest approved; the official round re-executes the 16 phases (DEC-155). Session 7B (closed): annotated tag `prereg-v2` on `53e72fc`, pushed, `--check` passed (DEC-156). Next: the official round. M1, M2 and M3 are implemented and tested with synthetic data, with no empirical validation and no real run.
- Session 8A (2026-12-14, DEC-157): official round plan approved; cap of `potential_maps` raised to 3,520 MB; backup of the outputs before the round. Round started 2026-12-15 and stopped (not complete): PRT F7 refused `H5.CH` (OQ-141), corrected in M3 (D-M3-008, DEC-158); IND M3 peaked at 4,404 MB, so M3 runs in blocks per member (D-M3-009, DEC-159). Registration amended by `prereg-v2-a1` and `prereg-v2-a2` (`docs/prereg/`); the round ran 2026-12-15 (HEAD `1deeac6`, exit 0, PRT 11 min, IND 66 min, BRA 164 min, peaks 698, 3,781 and 4,927 MB) and was `complete: false` for OQ-142. Owner decision of 2026-12-16 (DEC-160, `prereg-v2-a3`, post-round): hydro is evaluable in BRA only and `not_evaluable` in PRT and IND (L-313). The calculations of `prereg-v2-a2` were reused (60 of 60 manifests success, 497 artifacts hashed, 0 mismatches) and the finalizer alone ran at `46866e1` (invocation `20261216T023657Z-699973b1`): `official_round.json` is `complete: true`, no problems. Owner acceptance pending; F8 not run.
- Post-declaration (2026-12-28 to 29): F2a sped up and `prereg-v2-a4` registered (DEC-165, DEC-166, `docs/prereg/prereg-v2-a4.md`, D-F2a-033, D-F8-029); the round stays under `prereg-v2-a3`. Caps of `climate_forcing` and `adaptive_expansion` raised.

Gates before the definitive digest and `prereg-v2`:

| Item | State | What is left |
|---|---|---|
| Climate inputs pinned and verified (OQ-139, L-300) | resolved with limitation | L-300, L-301 |
| Future `dis` values (OQ-133) | resolved | none (135 of 135 equal, DEC-145) |
| `C_m` of H3 (OQ-136) | resolved with limitation | gross potential; net potential not proven (L-292, L-298) |
| Raw inputs that are not climate files (OQ-140) | resolved with limitation | L-302 to L-307; owner review of the implementation |
| Rules of H3 to H5 (M-F7-16, A-14) | resolved | descriptive, no verdict (DEC-151) |
| F7 implementation | implemented | DEC-152; synthetic tests only, owner review of the code |
| Input gate during acquisition (L-307) | implemented (M-F4-09, METHODOLOGY 11.5.0) | DEC-151 session; synthetic tests only |
| Digest of code, configuration and environment (M-F7-13) | implemented (subset version 7, DEC-153, DEC-154); rebuild from the lock demonstrated | none: tag `prereg-v2` created (DEC-156) |
| Fleet coverage by candidate cells (OQ-132) | closed with scope limitation (L-314) | measured from official outputs |
| National totals under the cost scenarios (OQ-131) | closed with scope limitation (L-316) | F6 and F8 totals; F7 uses nominal parameters (M-F7-01) |
| OQ-097, OQ-099 to OQ-103, OQ-106 | awaiting owner | code and baseline choices; no rule of H1 to H5 depends on them |
| OQ-098 (TeX compilation of F8) | closed | all 42 `.tex` tables compile with MiKTeX (pdfTeX 4.27, MiKTeX 26.5) with no overfull box; wide tables split by columns (D-F8-022); figures inspected |

## References

Open questions: `docs/OPEN_QUESTIONS.md` (OQ-132 is measured by the official run). Limitations: `docs/LIMITATIONS.md`. Decisions: `docs/DECISIONS.md`. Index: `docs/README.md`.

## 2026-12-05 OPERATIONAL CLOSEOUT

**Verified:** OQ-043 targeted tests: 36 passed; targeted Ruff: all checks passed. This is not a full-suite validation.

**Still running at last check:** climate acquisition download processes PID 16320 and PID 13344. Preserve both. After completion, run `verify` and `validate --from-year 2071`. Then finish F4-v2 wiring, F5 integration and regenerate affected outputs under the diagnostic-only wind-factor rule. OQ-118 is resolved in design by DEC-106, not operationally complete. Do not report acquisition, validation, downstream integration or full-suite testing as finished.

- Promotion of DEC-107 (2026-12-06/07): BRA, PRT and IND regenerated at 0.05 degrees (F4, F5, F6 and dependents) after archiving the previous outputs (`_archive/<ISO>/0p05+0p1/pre-oq043-promotion-20261206/`, SHA-256 manifest). PRT and IND: 78 of 78 parquet files identical to the archived ones, only the additive `member_flags` column is new. The 0.1 degree scale is not regenerated (V-07 scale check pending). Not committed.
- 0.1 degree regeneration (2026-12-07, DEC-108, not committed): PRT, IND and BRA regenerated (external_inputs, climate_forcing, hazard_context, technical_potential, lcoe_modeling; no figures, D-11), exit 0, 10 phases `success` each; differences against the archive are DEC-107 classes only; ruff clean, synthetic end-to-end and hand validators passed, suite 2,635 passed and 2 skipped. Evidence: `docs/evidence/oq118_123/`. The V-07 scale check itself is not claimed.
- F4 v2 integration (2026-12-07, DEC-109, METHODOLOGY 3.3.0, not committed): `python main.py <ISO> --f4-version v2` runs climate_forcing, hazard_context and climate_maps in `outputs_f4v2/<ISO>/` with its own `manifest_f4v2.json`; F4 v1 stays the default and `outputs/` is never written. PRT, IND and BRA exit 0; `scripts/audit/validate_f4v2_outputs.py`: 23 PASS and 0 FAIL in each country; 39 maps per country (2071-2100, 0.05 degrees). MPI and UKESM `tasmax`/`pr` 2041-2070: 48 files, 4.26 GB, copied from CRAEI with SHA-256 on both sides; hazard_context has five models. V-07 comparison (0.1 vs 0.05 degrees): `docs/evidence/v07/`. Evidence: `docs/evidence/f4v2/`, `docs/evidence/v07/`, `docs/evidence/oq118_123/`.
- F5 and F6 on F4 v2 with real data (2026-12-07, DEC-110, not committed): BRA, IND and PRT at 0.05 degrees, `scripts/audit/run_f5_f6_f4v2.py`, outputs only under `outputs_f4v2/<ISO>/{technical_potential,lcoe_modeling}` (28 files each, SHA-256 manifest); `scripts/audit/validate_f5_f6_f4v2.py`: 57 PASS and 0 FAIL in each country. L-266 retired; the thesis chain is still CMIP6 until the verdict of OQ-126. L-267 retired (flag not applicable: reference wind within 1.4 percent across the five models). L-268: cause found (altitude limit of 3,000 m on the cell elevation, 10 of 28,707 parents; pixel invariant 2.6e-16); the V-07 criterion is proposed, not adopted, V-07 is not PASS (OQ-127). Evidence: `docs/evidence/f5f6_f4v2/`, `docs/evidence/l267_l268/`.
- Session 2026-12-08 (DEC-113, METHODOLOGY 4.0.0): the 45 historical `dis` products equal their global sources (`docs/evidence/2015soc_acquisition/value_verification.md`); `hydrology_forcing` and the kernels of M1 built with synthetic tests; OQ-119 closed, OQ-120 reopened (L-271); H1 and H2 made dimensionless (M-F7-14). `--plan` of BRA, IND and PRT: F1 to F3 `resume`, fingerprints unchanged. No real-data run of the new phase and no M1 run; `prereg-v2` not created.
- Session 2 (2026-12-07, DEC-111, DEC-112, METHODOLOGY 3.4.0): OQ-120, OQ-124, OQ-125, OQ-126 and OQ-127 resolved; F4 v2 runs in the orchestrator (`--plan` of BRA, IND and PRT: F1 to F3 `resume`, `climate_forcing` `refused` until `--rerun`); suite 2,648 passed (after one lint fix), synthetic end-to-end and hand validators passed (wind 19/19, solar 17/17). The `2015soc` historical download (90 files) was running and unverified at the last check.
- 2015soc acquisition, data verified (2026-12-07, not committed): the 90 outputs (30 global sources) were acquired by `scripts/data/acquire_isimip3b_water_global.py` (global file once, local bbox cut) because the server cut-out queue never started the jobs. 87 new plus 3 intact, 0 failures, 4.15 h; `--verify` and the structural check pass (90/90, 1850-2014). The local cut is proved value-identical to the server cut on one combination only. OQ-125 is unchanged and M1 has not run. Evidence: `docs/evidence/2015soc_acquisition/report.md`.

<!-- status-ledger:begin -->
| ID | State | Note |
|---|---|---|
| OQ-007 | CLOSED WITH SCOPE LIMITATION | No Tier 1-2 loss functions support quantitative hazard-loss modelling; hazard layers remain contextual. |
| OQ-013 | OPEN_PENDING_OWNER | Platform and hosting: opened by DEC-167; D3 decided in DEC-173 (GitHub Pages; address of the final site fixed at G2). |
| OQ-143 | OPEN_PENDING_OWNER | Licence of the bundle part derived from OSM distances (ODbL); opened by V3-03. |
| OQ-144 | OPEN_PENDING_OWNER | Publication of the candidate-cell silhouette (WDPA, FABDEM); opened by V3-03. |
| OQ-145 | OPEN_PENDING_OWNER | India line-cost range needs a documented source; opened by V3-03. |
| OQ-147 | OPEN_PENDING_OWNER | Two Indian regions (Dadra and Nagar Haveli, Daman and Diu) with no Natural Earth outline; opened by V3-04. |
| OQ-043 | CLOSED WITH SCOPE LIMITATION | Interval diagnostic, no mask in the main result; IPSL BRA ssp585 2071-2100 flagged (DEC-107, L-263). |
| OQ-057 | CLOSED WITH SCOPE LIMITATION | Validation-source register is incomplete; full independent benchmark validation is not claimed. |
| OQ-064 | DEFERRED_TO_V3 | Resolution sensitivity: V3 backlog; 0.05 degree fixed (DEC-161, L-317). |
| OQ-072 | CLOSED - ACADEMIC/NON-COMMERCIAL ONLY | FABDEM, REN and OSM source-specific attribution, share-alike, non-commercialisation and ODbL obligations remain applicable. |
| OQ-078 | CLOSED WITH SCOPE LIMITATION | Linux/fork issue was not reproduced; spawn migration remains deferred. |
| OQ-095 | DEFERRED_TO_V3 | 1.8x slowdown of BRA rivers and roads: V3 backlog (DEC-161). |
| OQ-097 | CLOSED_WITH_SCOPE_LIMITATION | F3 resource layer names fixed in code for solar and wind (DEC-161, L-315). |
| OQ-098 | CLOSED | F8 `.tex` tables and PDF figures compiled and inspected with MiKTeX (pdfTeX 4.27, MiKTeX 26.5, 2026-12-16); wide tables are split by columns (D-F8-022); no overfull box in 42 tables. Layout of values may change in later runs. |
| OQ-099 | CLOSED_WITH_SCOPE_LIMITATION | F1b technologies fixed in code (DEC-161, L-315). |
| OQ-100 | CLOSED | Default country list derived from the registry; BRA, PRT, IND are the v2 scope (DEC-161). |
| OQ-101 | CLOSED_WITH_SCOPE_LIMITATION | Output schema versions declared only by F1 and F1b (DEC-161, L-315). |
| OQ-102 | CLOSED_WITH_SCOPE_LIMITATION | Aligned raster keys of F2a fixed in `main.py` (DEC-161, L-315). |
| OQ-103 | CLOSED | Slope expectation of F1b settled (DEC-161). |
| OQ-106 | CLOSED_WITH_SCOPE_LIMITATION | ZZZ has no versioned fingerprint baseline; end-to-end test is the guard (DEC-161, L-315). |
| OQ-117 | CLOSED - TRANSIENT CI ANOMALY | Same-commit rerun passed without code changes; monitor future CI. |
| OQ-118 | CLOSED | F4 v2 opt-in wired (DEC-109); ISIMIP3b 2071-2100 maps at 0.05 degrees generated and validated in `outputs_f4v2`; V-07 compared (L-266, L-268). |
| OQ-119 | CLOSED | Option A (DEC-113): `sensitivity_proportional_discharge`, `S_i = delta_dis_i - 1`; dimensionless, capacity-based; no MWh per plant. |
| OQ-120 | CLOSED | GIPT September 2026 (sha256 `34749042...`) supplies `Other IDs (unit/phase)`: 13,573 records CC BY 4.0, 2,586 CC BY-NC 4.0 (TZ ID), 0 `unassigned`; all hydro is CC BY 4.0 (DEC-114, L-271). |
| OQ-121 | CLOSED | Design of M2 decided (DEC-125 to DEC-129): reference energy, supply-only counterfactual demand, nested planned scenarios F0 to F3, reference year R1, H3 rule; M2 built with synthetic tests only. |
| OQ-122 | CLOSED WITH SCOPE LIMITATION | Extremes enter neither the M3 selection nor H5 in v2 (DEC-143, L-296). |
| OQ-123 | CLOSED | MPI and UKESM tasmax and pr 2041-2070 copied and verified; hazard_context covers five models; 2071-2100 hazard excluded on purpose (L-265). |
| OQ-124 | CLOSED | Protocol approved (DEC-111). Thresholds of H1 and H2 approved 2026-12-09 and registered in `config/fleet_risk.yaml` (DEC-114); frozen by `prereg-v2` with the digest; H3 to H5 are descriptive (M-F7-16, DEC-151). |
| OQ-125 | CLOSED | Decided: acquire the historical `2015soc` of watergap2-2e, h08 and miroc-integ-land (download running, not yet verified); cwatm excluded from the water metrics of M1 (DEC-111, L-270). |
| OQ-126 | CLOSED | ISIMIP3b (F4 v2) is the chain of record of the thesis; CMIP6 is legacy (DEC-111, DEC-112). |
| OQ-127 | CLOSED | V-07 criterion adopted (limit n x 2^-53 and attribution to parent cells); L-268 closed (DEC-111; METHODOLOGY 3.4.0). |
| OQ-128 | CLOSED WITH SCOPE LIMITATION | H1 exploratory and descriptive, no p-value; no valid spatial null on the sparse fleet geometry (DEC-115, DEC-116, L-274). |
| OQ-130 | CLOSED | Region of a plant is the GADM 4.1 level-1 unit for BRA, PRT and IND; GEM label kept for comparison (DEC-117, M-M1-08, L-277). |
| OQ-129 | CLOSED WITH SCOPE LIMITATION | No licensed independent hydrography verified for Portugal or India; both exploratory (DEC-116, L-276). |
| OQ-133 | CLOSED | 135 future `dis` equal the official server cut-outs of their 45 sources (DEC-145, L-284). |
| OQ-134 | CLOSED WITH SCOPE LIMITATION | `low_risk` is neither defined nor used in v2 (DEC-143, L-295). |
| OQ-135 | CLOSED WITH SCOPE LIMITATION | `rho` continuous, no premium threshold (DEC-143, L-297). |
| OQ-136 | CLOSED WITH SCOPE LIMITATION | `C_m` written by M3 (DEC-144); gross potential, overlap unresolved (L-292, L-298). |
| OQ-137 | CLOSED WITH SCOPE LIMITATION | No hydro energy conversion in v2 (DEC-143, L-289). |
| OQ-138 | CLOSED WITH SCOPE LIMITATION | D3 is the demand of v2; official plans not ingested (DEC-143, L-288). |
| OQ-139 | CLOSED WITH SCOPE LIMITATION | Subset version 5 pins the 2015soc manifest, the hazard registry and ERA5 gust; resume verifies the files (DEC-149, L-300). |
| OQ-140 | CLOSED WITH SCOPE LIMITATION | Input manifests, gate and subset version 6 (DEC-150, L-302 to L-307). |
| OQ-131 | CLOSED_WITH_SCOPE_LIMITATION | No national aggregation of S15 and S16 (DEC-161, L-316). |
| OQ-132 | CLOSED_WITH_SCOPE_LIMITATION | Fleet coverage measured; IND wind 9.4% (DEC-161, L-314). |
<!-- status-ledger:end -->
