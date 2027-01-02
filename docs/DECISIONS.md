# DECISIONS.md: GeoFREA

Log of the architectural and methodological decisions of GeoFREA v2. Append-only: an existing entry is never edited or deleted. A decision that replaces another says in `Substitui:` which one (DEC-nnn and one sentence), and the old entry stays as written. The decisions of v1 (DEC-001 to DEC-100 of the v1 numbering) are in the tags `v1.0`, `v1.1` and `v1-final`; `docs/v1/inheritance.md` maps each one that still holds to its place in v2. The v1 numbers are not reused in the v2 numbering below: a v2 reference to a v1 decision is written "v1 DEC-nnn".

Entry template:

## [date] DEC-nnn - [module name]
Tipo: STRUCTURAL_PRESERVE | METHODOLOGY_REVISION | VERIFICATION_UPDATE
Descrição:
Justificativa (if METHODOLOGY_REVISION):
Referência (literature or discussion, if applicable):
Fase: (affected phase, optional)
Implementa: (the D-... of the phase record that applies the decision, optional)
Substitui: (DEC-nnn and one sentence, optional)

ID: `DEC-nnn`, where nnn is the position of the header in the file (the first entry header is DEC-001), written in the header of every entry.

---

## [2026-11-24] DEC-001 - GeoFREA v2 adopted
Tipo: METHODOLOGY_REVISION

Descrição: GeoFREA v2 replaces the decision machinery of v1. The question becomes the redistribution of generation of the existing and planned fleet by climate change, the supply gap it creates and the adaptive expansion that covers it (`docs/METHODOLOGY.md` v2.0.0, Sections 1 to 3).
- Modules: M1 fleet risk (GEM plants; relative change of runoff from the ISIMIP3b global hydrological models and of the solar and wind capacity factor), M2 supply gap, M3 adaptive expansion. Scope of v2.0: hydro, solar and wind fleet; solar and wind expansion; thermal plants in v2.1.
- Climate: five ISIMIP3b models (GFDL-ESM4, IPSL-CM6A-LR, MPI-ESM1-2-HR, MRI-ESM2-0, UKESM1-0-LL) x SSP1-2.6, SSP3-7.0, SSP5-8.5, bias adjusted; main window 2041-2070, reference 1995-2014. The 2071-2100 window is not in v2.0 (OQ-118). `tas` is acquired, not approximated by `tasmax` and `tasmin`. The four hydrological models (cwatm, h08, miroc-integ-land, watergap2-2e) are an ensemble: each hydrological member is (climate model, hydrological model, SSP), reported as median and range, and a sign is robust when at least 2/3 of the combinations agree.
- Robustness: sign agreement in at least 2/3 of the models, with the worst case and the median; cost uncertainty is a range of the totals, not an axis of futures (U-09).
- Leaves: the economic threshold and the satisficing ratio, PRIM scenario discovery, the 4000-draw convergence of F7, the top-k fraction, the relative max-regret as central metric, H1 to H5 of v1 and the explorer. F7 evaluates the 15 members with nominal parameters. The scale stays 0.05 degree, with 0.1 degree as a documented sensitivity.
- GEM has two separate uses: input of the fleet (M1) and external validation (F7b); no parameter is fitted to plants without a spatial train and test split (V-06).
- Guard: until the tag `prereg-v2` exists, the decision phases F7, M1, M2 and M3 refuse real data (M-F7-13); the lock `--real-run` stays.
- Records: the results of v1 stay in the tags `v1.0`, `v1.1` and `v1-final` and are summarised in `docs/v1/record.md`; `docs/v1/inheritance.md` has one row per item of v1 that carries over. The documents of the work tree describe only the current state; the history is in git.

Justificativa: the diagnosis of v1 (`docs/v1/record.md`) showed that the cost threshold and the satisficing ratio did not discriminate between cells in most country and technology pairs, that cost uncertainty shifted all cells together without changing their order, and that the 72,000-future evaluation answered a question (ranking of sites) that is not the one the thesis needs (what climate does to the generation of the fleet and where to compensate it).

Referência: author's design of 2026-11-24 (Part A of `GeoFREA_v2_desenho_e_comandos.md`); author's verdicts on the cleanup proposal (`decisoes_302_v2.md`: P1 to P6, D1 to D13). Verdicts that shape the repository: only what v2 uses or cites stays in the work tree; everything else is in the tags and, outside git, in `_arquivo_GeoFREA/`; `docs/evidence/` holds only the reports cited by the v2 documents; IDs of v1 cited in code are rewritten at COMMAND 306 (no `v1:` prefix); the configuration sections of the removed machinery leave at COMMAND 306 under proof that no phase F1 to F3 becomes stale; `explorer` and `exploratory_analysis` leave at COMMAND 306.

Fase: all
Implementa: not applicable (adopts the specification)

## [2026-11-24] DEC-101 - ISIMIP3b acquisition of the v2 climate channel
Tipo: STRUCTURAL_PRESERVE

Descrição: the ISIMIP3b data of the v2 channel are acquired by the package `src/geofrea/climate_acquisition/`, with its own configuration (`config/climate_acquisition.yaml`) and its own manifest (`raw/isimip3b/isimip3b_v2_manifest.json`), outside the code and the configuration fingerprints of F1 and F1b (`docs/data/isimip3b_v2_acquisition.md`).
- Scope: the five GCMs of S-04, SSP1-2.6, SSP3-7.0 and SSP5-8.5 and the historical experiment of the reference window; daily `tas`, `rsds` and `sfcwind`; monthly `dis` and `qtot` of the four global hydrological models; BRA, IND and PRT. The files `pr`, `tasmax` and `tasmin` of the hazard channel are not touched.
- Code adapted from CRAEI carries the provenance header of A-11; nothing is imported from CRAEI. The CRAEI tree is read only: the Brazil files it holds are copied with the hash checked on both sides, and the rest is cut on the ISIMIP server, with an alternative source if the cut-out fails.
- The registration in F1 and the sanity ranges in F1b enter with the design command of M1, which makes those phases stale; no fingerprint is rebaselined for it.
- Result: 1,020 files, 28.0 GB, 660 cells of the matrix variable x GCM x hydrological model x SSP x country, none a gap of the server; 280 files copied from CRAEI, 737 cut by the server, 3 by the cropped global file. The human-forcing scenario of the discharge is OQ-125.

Justificativa: the acquisition is a data-preparation step that M1 to M3 and F4 read; keeping it outside the fingerprints leaves F1 to F6 resumable until the phases that consume the data are designed.

Referência: author's verdicts on COMMANDS 305 and 305A (`vereditos_303_305.md`); A-11 and S-09 of `docs/METHODOLOGY.md`.

Fase: F1, F1b (registration deferred), M1
Implementa: not applicable

## [2026-11-25] DEC-102 - v1-only decision machinery removed
Tipo: STRUCTURAL_PRESERVE

Descrição: the code, tests, configuration and scripts that only the decision machinery of v1 used are out of the work tree; v1 stays reproducible by the tags `v1.0`, `v1.1` and `v1-final`.
- Phases and packages out: `robustness_analysis` (F7: regret, satisficing, rankings, H1 to H5, PRIM, scenario discovery, the draws per future), `robustness_maps`, `sample_size_convergence` (the 4000-draw convergence), `exploratory_analysis`, `cross_country_h4` and `explorer` (E1). The kernel of the LCOE and the cost ranges stay.
- F8 keeps T-M1, T-M2, T-M3, T-R1, T-R2, T-R3, T-R9, T-R11 and T-O3; T-R4 to T-R8, T-R10, T-R12, T-O1, T-O2 and T-X1 to T-X4 are out. T-R9 reads the F7b tables and has its own module.
- Configuration out: the sections `thresholds`, `hypothesis_rules`, `national_targets`, `hazard_thresholds`, `prim` and `synthesis` of `experiments.yaml`, `irena_reference.yaml`, the entries of the removed phases in `phases.yaml` and `memory_budget.json`. The proof P of the three countries gives F1 to F6 in `resume`.
- Guard: a `PhaseSpec` declared `preregistered=True` is refused on a real country until the annotated tag `prereg-v2` exists and the pre-registered subset equals the one in it. The new F7 and M1 to M3 are declared that way; F6 is not. The subset holds the ranges of `discount_rate`, the three parameter sensitivities and `windows.sensitivity`; the decision rules join it when they are designed (OQ-124).
- Scripts: `scripts/` is `data/`, `audit/`, `maintenance/` and `synthetic/`; the one-off scripts and their tests are out.
- Numbering: the numbers DEC-001 to DEC-100 of v1 are cited in `docs/v1/inheritance.md`, so a new DEC after DEC-001 would collide with one of them; the numbers of v2 start at DEC-101 and the lint refuses a number that does not come after the previous one or that a v1 document cites.

Justificativa: v2 does not rank sites by a threshold or by satisficing, so the machinery that did is dead code and its tests are noise; the guard of the decision phases must not name phases that do not exist yet.

Referência: A6 of `GeoFREA_v2_desenho_e_comandos.md`; author's verdicts on the cleanup (`decisoes_302_v2.md`, D5, D11, D13) and on COMMANDS 303 to 305 (`vereditos_303_305.md`, section 2).

Fase: all
Implementa: not applicable
Substitui: not applicable

## [2026-11-30] DEC-103 - METHODOLOGY 2.0.1 wording fix
Tipo: STRUCTURAL_PRESERVE

Descrição: `docs/METHODOLOGY.md` goes to version 2.0.1 (PATCH). The sentence of Section 4 on the modules M1, M2 and M3 and the rebuilt F7, written five times in a row, is written once. No item, result definition or phase contract changes.

Justificativa: wording fix under the change protocol of Section 0.

Referência: author's authorization of the METHODOLOGY edit, limited to the repeated sentence, the version, the changelog and this entry (2026-11-29).

Fase: all
Implementa: not applicable
Substitui: not applicable

## [2026-11-30] DEC-104 - Layout of the outputs, METHODOLOGY 3.0.0
Tipo: STRUCTURAL_PRESERVE

Descrição: `docs/METHODOLOGY.md` goes to version 3.0.0. A-08: the outputs of a country are `outputs/<ISO3>/<phase_name>/{data|tables|figures|maps}`, the same folders at every cell size, with the scale as a suffix of the file names (`__0p05`, `__0p1`; none on the data of the phases that do not depend on the cell size), the summary of each phase as `<phase_name>/summary__<scale>.json` and the manifests `manifest.json` and `manifest__0p1.json`. A phase writes only in its own folder. The audit report of F1b is `data_quality_audit/tables/audit.txt`. M-F3-05: the last sentence follows. No result definition changes; the phases whose code changed run again.

Justificativa: one rule for every path, built by `core/paths.py` and `core/scale.py` only; five phases wrote in the folder of another one, and the scale changed the folder of some phases and not of others.

Referência: author's verdicts P-1 to P-6 on the plan of the lots L3 and L4 (2026-11-30); closes OQ-096.

Fase: all
Implementa: A-08, M-F3-05
Substitui: not applicable

## [2026-12-02] DEC-105 - METHODOLOGY 3.0.1 reference fix
Tipo: STRUCTURAL_PRESERVE

Descrição: `docs/METHODOLOGY.md` goes to version 3.0.1 (PATCH). The sentence of Section 12 on the location of the operational state names `docs/STATUS.md` (the only manual source of operational state) instead of the retired progress file. No item, result definition, parameter or phase contract changes.

Justificativa: reference fix under the change protocol of Section 0, which bumps the version at every change.

Referência: author's authorization of the version bump, limited to this reference, the version, the changelog and this entry (2026-12-02). Consequence checked by reading `main.py` and `core/orchestrator.py`: the version enters the run ID (which already changes with every commit) and is recorded in each phase entry of the manifest; no manifest is regenerated and no comparison of it with the methodology version was found in the staleness logic (to be proved with `--plan`, reserved for a separate task).

Fase: all
Implementa: not applicable
Substitui: not applicable

## [2026-12-04] DEC-106 - Window 2071-2100 enters the climate maps; outputs architecture
Tipo: STRUCTURAL_EXTEND

Descrição: (a) OQ-118, owner verdict: the window 2071-2100 enters the `climate_maps` at 0.05 degrees only (D-11 unchanged: no 0.1 degree figures); it stays out of every other phase, member set and result. S-05 is edited (METHODOLOGY 3.1.0). The inputs rsds, tas and sfcWind of 2071-2100 are not on disk (ISIMIP3b blocks 2041-2070 only; the discharge already reaches 2100), so the maps wait for their acquisition. (b) Outputs: active outputs keep their canonical paths (no mass move of the 2,933 files: it would change the paths the manifests and the resumption read); proven historical, superseded or unused artifacts go to an archive tree `_archive/<ISO>/<scale>/<phase>/<run_id>/` with one movement manifest per batch (origin, destination, country, scale, phase, size, SHA-256, reason, consumers, substitute, date); a file leaves the archive only when it is redundant, has no consumer, its substitute is regenerated and validated, and the removal is recorded. Proposal A-08 is used as reference only where it respects these rules.

Justificativa: owner decisions of 2026-12-04 after COMMAND 308.

Referência: OQ-118; METHODOLOGY S-05 and A-08; `docs/STATUS.md` (post-308 items).

Fase: F4
Implementa: S-05
Substitui: not applicable

## [2026-12-06] DEC-107 - Wind factor without mask as the main result; reference-wind flag; mask as sensitivity
Tipo: STRUCTURAL_MODIFY

Descrição: owner decision on OQ-042 option C and OQ-043. (a) The main result of F4/F5/F6 keeps every `delta_wind` as computed (no mask); the interval [0.5, 1.5] is diagnostic (METHODOLOGY 3.2.0, M-F4-07). (b) GFDL-ESM4 is preserved without an invalidity flag. IPSL-CM6A-LR is preserved and flagged `LOW_REFERENCE_WIND_BASELINE` for BRA, ssp585, 2071-2100 (its CMIP6 historical wind is about 0.40 of the W5E5-anchored one over the Amazon): no automatic exclusion, no clipping or winsorization, and no replacement of the reference without validation. The additive column `member_flags` of the F5 aggregates carries it (schema version unchanged). (c) The with-mask variant is a sensitivity analysis: fixed universe of 178,289 candidate cells, percentages per member against the masked run, absences reported apart (`scripts/sensitivity/wind_mask_sensitivity.py`). (d) Isolated F5/F6 runs showed no change of ranking or classification; official outputs were archived (SHA-256 manifest, DEC-106 pattern) and regenerated.

Justificativa: the masked forcing removed 42,947 of 10,583,591 BRA cell-members, mostly of two members, and made the like-for-like set differ between runs.

Referência: OQ-042, OQ-043, M-F4-07, DEC-106.

Fase: F4
Implementa: M-F4-07
Substitui: not applicable

## [2026-12-07] DEC-108 - 0.1 degree regenerated; OQ-118 and OQ-123 closed with scope limitation
Tipo: STRUCTURAL_EXTEND

Descrição: (a) PRT, IND and BRA were regenerated at 0.1 degrees (external_inputs, climate_forcing, hazard_context, technical_potential, lcoe_modeling; `climate_maps` and `overview` not run, D-11) from the archived state of DEC-107; 0.05 degree outputs untouched; evidence in `docs/evidence/oq118_123/`. The differences against the archive are the DEC-107 classes only. (b) OQ-118 (owner, 2026-12-07: close what is verifiable, the rest as limitation): acquisition, `verify`, validation, member key, wind factor and flag, F4 v1/v2 coexistence and the F5/F6 interface are verified; wiring of F4 v2 and the 2071-2100 `climate_maps` on ISIMIP3b are not done and go to L-264. (c) OQ-123: `tasmax` and `pr` are acquired for three models and 2041-2070 only; no data invented; the gap is L-265.

Justificativa: owner verdict of 2026-12-07 and the check of the files on disk.

Referência: OQ-118, OQ-123, DEC-106, DEC-107, L-264, L-265.

Fase: F4
Implementa: S-05, M-F1-04
Substitui: not applicable

## [2026-12-07] DEC-109 - F4 v2 wired as an opt-in path; M-F4-01 option B; hazard channel of five models; V-07 compared
Tipo: STRUCTURAL_EXTEND

Descrição: (a) Owner verdict of 2026-12-07 on M-F4-01, option B: the `member` key of F4 v2 is `v2_<model>_<ensemble>_<ssp>_<start>_<end>`; F4 v1 keeps its key and stays the default. METHODOLOGY 3.3.0 (MINOR: the protocol of Section 0 reserves MINOR for an item added without changing a result; the verdict fixes a key that no result had used, and no v1 output is migrated). (b) `python main.py <ISO> --f4-version v2` runs `climate_forcing`, `hazard_context` and `climate_maps` of the ISIMIP3b chain (`climate_forcing_v2/pipeline.py`, `runner.py`) and writes only under `GEOFREA_DATA_DIR/outputs_f4v2/<ISO>/`, with its own resumable `manifest_f4v2.json`; the generic orchestrator, the manifests of `outputs/` and the F4 v1 code are unchanged. The tables keep the contract F5 and F6 read; F5 and F6 were exercised on them in tests, not run on real data (L-266). (c) 2071-2100: a second table pair, read only by the climate maps (S-05, DEC-106); the maps of both windows at 0.05 degree were produced for BRA, IND and PRT (L-264 retired). (d) OQ-123: `tasmax` and `pr` of MPI-ESM1-2-HR and UKESM1-0-LL (historical and the three SSPs, 2041-2070; 48 files, 4.26 GB) were not downloaded: the CRAEI archive held them, and they were copied by the mechanism of OQ-036 (route b) with SHA-256 of source and destination equal, checks of unit, period, calendar and grid, and entries in `isimip3b_registry.json` (120 entries; evidence `docs/evidence/oq118_123/hazard_copy_mpi_ukesm.csv`); the hazard channel now covers five models for 2041-2070; 2071-2100 stays out by DEC-106 (L-265). (e) `annual_mean` of `climate_forcing_v2/series.py` accumulates in float64 (a float32 mean of 290 K values was off by up to 1e-4 K). (f) The member flag of DEC-107 is not transferred to F4 v2 (L-267). (g) V-07 compared formally for the three countries (`scripts/audit/v07_scale_comparison.py`, `docs/evidence/v07/`); one deviation from the invariant of M-F3-06 is recorded (L-268). (h) OQ-118 and OQ-123 are resolved and leave `docs/OPEN_QUESTIONS.md`.

Justificativa: owner verdict and authorization of 2026-12-07; the v2 tables could not enter the generic orchestrator without rewriting its manifests, so a separate root keeps every historical output untouched.

Referência: OQ-118, OQ-123, DEC-106, DEC-107, DEC-108, L-264, L-265, L-266, L-267, L-268, M-F4-01, M-F1-04, S-05, V-07.

Fase: F4
Implementa: M-F4-01, M-F1-04, S-05
Substitui: DEC-108 (b) and (c)

## [2026-12-07] DEC-110 - F5 and F6 run on F4 v2 with real data (L-266); L-267 not applicable; cause of L-268 found; V-07 criterion proposed
Tipo: STRUCTURAL_EXTEND

Descrição: (a) L-266: F5 and F6 were run on the real ISIMIP3b tables of BRA, IND and PRT at 0.05 degree with `scripts/audit/run_f5_f6_f4v2.py` (explicit `climate_dir`; outputs only under `outputs_f4v2/<ISO>/{technical_potential,lcoe_modeling}`; F6 checkpoints redirected out of `interim/`; run without `--production`, as the historical outputs; manifest with SHA-256 of 28 files per country). `scripts/audit/validate_f5_f6_f4v2.py`: 57 PASS and 0 FAIL in each country (members equal to `members.yaml` in every table, 16 = `m0` + five models x three SSPs of 2041-2070, none of 2071-2100; finite values; aggregates equal to the per-cell tables to 1e-13; supply curves monotone and ending at the member totals; the reference member `m0` with the same cells, eligible area, capacity and energy as the CMIP6 chain; the cell dropped by F6 for a non-finite LCOE is the same as in the CMIP6 chain; schemas equal; hashes; nothing under `outputs/<ISO>` written). Evidence: `docs/evidence/f5f6_f4v2/`. The generic orchestrator, `src` and the historical outputs are unchanged; F5 to F8 of the thesis still read the CMIP6 chain (OQ-126). (b) L-267: the flag `LOW_REFERENCE_WIND_BASELINE` does not apply to F4 v2. Its condition (a CMIP6 historical wind of 0.40 of the W5E5-anchored one) is absent: the ISIMIP3b files are W5E5-anchored and the five models agree on the 1995-2014 mean wind within 0.5 percent (BRA, IND) and 1.4 percent (PRT). Not transferred by name. (c) L-268: the 1.595 km2 of IND wind central is the altitude limit of 3,000 m (M-F3-04) applied to the cell elevation at two cell sizes (10 of 28,707 parent cells decide differently); the pixel invariant of M-F3-06 holds to 2.6e-16 (relative) in the 18 cases of the three countries. (d) V-07, proposal only (METHODOLOGY unchanged, V-07 not declared PASS; OQ-127): PASS when, for every country, technology and scenario, (i) the sums of `cell_area_km2` and `eligible_area_km2` over all cells at 0.05, at 0.1 and in `cells_0p1deg_<tech>` differ by at most n x 2^-53 relative, n the number of terms (the worst-case rounding bound of a float64 sum; 3e-11 for 3e5 cells; observed 2.6e-16), and (ii) the difference of the eligible area of the candidate cells is explained, within the same bound, by the parent cells whose cell-level decision differs, each listed with the attribute that crosses its criterion (IND wind central: 10 parents, residual 2.7e-11 km2). The statistics that depend on cell attributes (energy, capacity, LCOE) are reported side by side, as V-07 already says, and are not judged against a number: their difference (1e-6 to 1e-4 in the comparison of 2026-12-07) is the modifiable-areal-unit effect the check exists to measure.

Justificativa: owner authorization of 2026-12-07 to run F5 and F6, investigate L-267 and L-268 and propose, without editing METHODOLOGY, a criterion for V-07; no value of the criterion was chosen to make a result pass: both bounds come from float64 arithmetic and from the structure of the candidate rule.

Referência: L-266, L-267, L-268, OQ-126, OQ-127, DEC-107, DEC-109, M-F3-04, M-F3-06, M-F4-07, V-07.

Fase: F4, F5, F6
Implementa: M-F4-01, M-F3-06
Substitui: nenhuma

## [2026-12-07] DEC-111 - Owner verdicts: ISIMIP3b is the chain of record (OQ-126); V-07 criterion adopted (OQ-127, L-268); 2015soc historical for three hydrological models (OQ-125); protocols of OQ-120 and OQ-124
Tipo: STRUCTURAL_EXTEND

Descrição: (a) OQ-126 closed: the ISIMIP3b chain (F4 v2) is the forcing chain of record of the thesis; the CMIP6 chain (F4 v1) becomes legacy and archive. The texts that called F4 v2 an opt-in path are replaced (METHODOLOGY 3.4.0 M-F4-01, phase record D-F4-016, PIPELINE_GUIDE, STATUS). (b) OQ-127 closed: the V-07 criterion proposed in DEC-110 (d) is adopted (limit n x 2^-53 on the sums and attribution of the candidate-set difference to the parent cells whose cell-level decision differs) and written in METHODOLOGY V-07; L-268 is closed with reference to `docs/evidence/l267_l268/`. (c) OQ-125 closed: the historical `2015soc` experiment of watergap2-2e, h08 and miroc-integ-land is to be acquired, so the relative change of discharge isolates the climate signal; cwatm, which has only `histsoc` in the historical experiment (mixing the change of human forcing with climate), does not enter the water metrics of M1 (METHODOLOGY 3.4.0 M-M1-04, L-270). The acquisition runs the existing ISIMIP3b fetcher with `config/climate_acquisition_2015soc.yaml` (water only, three models, own manifest and plan; `--config` option added to the CLI), into `raw/isimip3b/water/` without overwriting any file (the names carry `2015soc`). At the time of this entry the plan lists 90 files (3 models x 5 GCMs x `dis`, `qtot` x 3 countries, 0 gaps) and the download is running; the verified result is not yet recorded. (d) OQ-120 closed with the protocol approved: the canonical GEM table enters `raw/gem_canonical/` with provenance (origin, date, hash), the commercial part separable, and the build script in `scripts/`; execution is in the M1 command. (e) OQ-124 closed with the protocol approved: the statistics, thresholds and verdict rules of H1 to H5 are drafted after the design of M1 to M3 and frozen in the tag `prereg-v2` with a widened digest.

Justificativa: owner verdicts and authorization of 2026-12-07, including the edit of METHODOLOGY (Section 0 protocol, version 3.4.0).

Referência: OQ-120, OQ-124, OQ-125, OQ-126, OQ-127, L-266, L-268, L-270, DEC-109, DEC-110, M-F4-01, M-M1-04, V-07, M-F7-13.

Fase: F4, M1
Implementa: M-F4-01, M-M1-04, V-07
Substitui: DEC-109 (b) where it calls F4 v2 opt-in; DEC-110 (d) as a proposal

## [2026-12-07] DEC-112 - F4 v2 runs in the generic orchestrator
Tipo: STRUCTURAL_EXTEND

Descrição: `climate_forcing`, `hazard_context` and `climate_maps` run the ISIMIP3b chain through the orchestrator (artifacts, hashes, fingerprints, `--plan`, manifest of the country), under `outputs/<ISO>/<phase>/`; the ids of `config/phases.yaml` are unchanged. `main.py --f4-version auto|v1|v2` (default `auto`): v2 for a real country, v1 (CMIP6, legacy) for a synthetic fixture country (L-269) or on request. `climate_forcing` registers the sensitivity pair of 2071-2100, which `climate_maps` requires. The separate runner and its run record (`climate_forcing_v2/runner.py`, `record_phase`) are removed; `outputs_f4v2/`, its `manifest_f4v2.json` and the audit scripts stay untouched as historical evidence until the one decided run settles their destination. The existing outputs of `outputs/` are not rewritten: the plan of BRA, IND and PRT shows F1 to F3 `resume` (not stale) and `climate_forcing` `refused` until it is named in `--rerun` (its recorded artifact keys differ), the regeneration of F4 onwards being the decided run.

Justificativa: owner instruction of 2026-12-07 (item 6) after DEC-111 (a); a separate manifest could not carry the stale and dependency rules of the other phases.

Referência: DEC-109, DEC-111, OQ-126, L-269, M-F4-01, A-08.

Fase: F4
Implementa: M-F4-01, A-08
Substitui: DEC-109 (b)

## [2026-12-08] DEC-113 - OQ-119 option A; hydrology_forcing phase; dimensionless H1 and H2; OQ-120 stays open; 2015soc historical `dis` verified
Tipo: STRUCTURAL_REPLACE

Descrição: (a) OQ-119 closed, option A (owner instruction of 2026-12-08): hydro sensitivity `S_i = delta_dis_i - 1`, product `sensitivity_proportional_discharge`, an approximation of hydrological sensitivity and not a simulation of operation or a forecast of generation; metrics weighted by capacity (`S_region`, `L_i`); no reference generation, so no MWh per plant (M-M1-02, M-M1-03, M-M1-05). (b) New phase `hydrology_forcing`, a sibling of `climate_forcing` in F4, in the orchestrator, with its own code fingerprint and an empty config scope; F1 to F3 and the solar and wind phases keep their fingerprints (`--plan` of BRA, IND and PRT: `resume`, unchanged). It is not a default target phase; no real-data run before `prereg-v2`. (c) M-F7-14 fixes the dimensionless statistics of H1 and H2 (U-09 2/3 agreement); numeric thresholds stay for `prereg-v2` (OQ-124). (d) Association classes and coverage (M-M1-06, M-M1-07); the distance limit is the 95th percentile of the exact-coordinate plants, provisional. (e) OQ-120 reopened: the pinned GEM release has no `Other IDs (unit/phase)` column, so the licence separation is not materially proved (all 16,159 records `unassigned`); the builder accepts an official GEM release as a licence crosswalk by unit id. (f) The 45 historical `dis` products equal their global sources (`docs/evidence/2015soc_acquisition/value_verification.md`).

Justificativa: owner instruction of 2026-12-08, including the edit of METHODOLOGY (Section 0; the change of a result definition is MAJOR, 4.0.0). The sibling phase keeps the solar and wind cache valid.

Referência: OQ-119, OQ-120, OQ-124, OQ-125, L-270, L-271, L-272, L-273, DEC-111, M-F4-03, M-M1-02, M-M1-03, M-M1-05, M-M1-06, M-M1-07, M-F7-14, U-09.

Fase: F4, M1, F7
Implementa: M-F4-03, M-M1-02, M-M1-03, M-M1-06, M-M1-07, M-F7-14
Substitui: DEC-111 (OQ-120 closed) in its closure of OQ-120

## [2026-12-09] DEC-114 - H1 and H2 parameters approved; association limit per country; OQ-120 closed; OQ-128 and OQ-129 opened

Decisão: (a) Owner approval of the parameters of H1 (`min_region_plants` 5, `min_region_capacity_share` 0.05, `min_cancellation` 0.20, `alpha` 0.05, `n_perm` 999, `seed` 20261209) and H2 (`top_fraction` 0.20, `min_plants` 20, `min_top_share` 0.60, `min_excess_over_capacity` 0.20), registered in `config/fleet_risk.yaml` (inside the pre-registered subset, SUBSET_VERSION 3) and not yet frozen; sensitivity grids and `threshold_sensitive` classification. (b) H2 benchmark: the same plants, ranked by `L_i`, against the capacity of the negative population; `not_evaluable` below 20 plants or with no exposure. (c) The H1 permutation moves the signal among hydrological cells; the synthetic power analysis (`docs/evidence/m1_power/`) shows that it is not valid for a spatially autocorrelated field and that the criteria alone are met under noise, so the p-value is descriptive and OQ-128 asks for the null. (d) `L_i` is capacity-equivalent MW, not dimensionless; `l_i = w_i max(0, -S_i)` is the dimensionless form; the contract column is `exposure_capacity_mw`. (e) Association limit per country: Brazil 1,202 m (GDW verification, stable for windows of 5 to 25 km); Portugal and India exploratory, no limit, the Brazilian limit not transferred (OQ-129). (f) OQ-120 closed: GIPT September 2026 crosswalk, 13,573 CC BY and 2,586 CC BY-NC records, 0 unassigned. (g) Layers and hashes of HydroBASINS, GDW and the national sources in `docs/data/m1_independent_sources.md`. METHODOLOGY 5.0.0 (MAJOR).

Justificativa: owner instruction of 2026-12-09 (parameters, power analysis, per-country association, edit of METHODOLOGY under Section 0). The power analysis does not change the approved values; its deficiency finding on H1 is reported and stops the confirmatory reading of the p-value.

Referência: OQ-120, OQ-124, OQ-128, OQ-129, L-271, L-272, L-273, L-274, DEC-113, M-M1-01, M-M1-02, M-M1-06, M-M1-07, M-F7-14, U-09.

Fase: M1, F7
Implementa: M-M1-01, M-M1-02, M-M1-06, M-M1-07, M-F7-14
Substitui: DEC-113 (d) on the provisional pooled limit, DEC-113 (c) on the unset thresholds

## [2026-12-09] DEC-115 - H1 exploratory and descriptive in v2; documentation of the hypotheses in LaTeX

Decisão: (a) H1 is an exploratory, descriptive hypothesis in v2: no confirmatory significance test and no reported p-value (OQ-128 option b). The indicators are kept: `S_i`, `L_i` (capacity-equivalent MW) and `l_i`, regional indicators, cancellation index, regional coherence and the 2/3 agreement of the combinations, which is an ensemble-agreement measure and not evidence of independence. (b) Evidence: the cell permutation is invalid under spatial autocorrelation (0.35 and 0.40 against 0.05, 100 replicates); the Gaussian null is conservative with low power; Moran spectral randomization is inflated with trend or non-stationary variance; its detrended and standardized variants keep residual inflation (22/300 in the stationary scenario, out-of-sample upper limits to 14.4%) and absorb up to 72% of a trend-aligned effect; Arthur's fixed-Moran's-I resampling rejected in 22% to 100% of 50 replicates in Brazil and 28% to 88% in India on a sparse cell graph (40 of 165 Brazilian cells isolated, 40.2% of the capacity), with convergence in 68% to 87% of the surrogates in Portugal. All screening, no real `delta_dis`; files in `docs/evidence/m1_power/` and `docs/evidence/m1_spatial_null/`. (c) Each hypothesis H1 to H5 gets its own scientific documentation in `docs/thesis/hypotheses/` (methodology and results/discussion kept separate, written from the code and evidence, placeholders for results not yet produced); H1 written, template for H2 to H5. METHODOLOGY 6.0.0 (MAJOR): M-F7-14 altered, M-F7-15 added. The registered parameters `alpha`, `n_perm` and `seed` of H1 stay in `config/fleet_risk.yaml` (frozen only by `prereg-v2`); whether to drop them is left to the author.

Justificativa: owner instruction of 2026-12-09 after the screening reports; no valid spatial null was found for the sparse fleet geometry, and the descriptive pattern still answers the question of H1.

Referência: OQ-128, L-274, DEC-114, M-F7-14, M-F7-15, U-09.

Fase: M1, F7
Implementa: M-F7-14, M-F7-15
Substitui: DEC-114 (c) on the descriptive p-value pending OQ-128

## [2026-12-09] DEC-116 - H1 configuration without p-value; OQ-128 and OQ-129 closed with scope limitation; Portugal not evaluable for H1

Decisão: (a) `alpha`, `n_perm` and `seed` leave `config/fleet_risk.yaml`, `FleetRiskH1` and `H1Rule`; the cell-permutation p-value, `confirmatory` and `cell` leave `evaluate_h1`, which reports `evidential_status: exploratory_descriptive`. The synthetic experiments keep their own scripts, parameters, seeds and results as evidence (`scripts/synthetic/`, `docs/evidence/m1_power/`, `docs/evidence/m1_spatial_null/`); `m1_power_analysis.py` carries a local copy of the historical p-value so it stays reproducible. (b) OQ-128 closed with scope limitation: five spatial-null families were screened, none valid on the sparse fleet geometry; shift-and-rotate was identified and not implemented. (c) Portugal: the GEM region field is empty for 38 of 41 plants (37 exact plants fall in `unknown`), so the structure has one eligible region and H1 is not evaluable there; the GADM level-1 audit (`docs/evidence/m1_regions/`) finds 3 candidate regions, but a change of the region source is not made here (see OQ-130). No region is created or altered. (d) OQ-129 closed with scope limitation: no licensed, independent hydrographic source with plant-river validation power was verified for Portugal or India; both stay exploratory, the Brazilian limit is not transferred. (e) METHODOLOGY 6.0.1 (PATCH).

Justificativa: owner instruction of 2026-12-09 (closure of the pending items of session 2).

Referência: OQ-128, OQ-129, OQ-130, L-272, L-273, L-274, DEC-114, DEC-115, M-F7-14.

Fase: M1
Implementa: M-F7-14
Substitui: DEC-114 (a) on `alpha`, `n_perm` and `seed`

## [2026-12-09] DEC-117 - Region of a plant: GADM level 1 for BRA, PRT and IND (OQ-130 closed)

Decisão: (a) The region of a plant is the GADM 4.1 level-1 unit that contains its point, by one point-in-polygon rule for the three countries, over plants with exact coordinates (M-M1-08). The GEM `subnational_unit` stays in the plants table as `region_gem` (original attribute and sensitivity comparison) and is never mixed with GADM inside a country. (b) A plant whose point is in no polygon or on the boundary of two names is left without a region and out of H1, counted and reported with its capacity share (Itaipu, 7,000 MW, 6.4% of the Brazilian exact capacity, lies in the border river; Bemposta II lies on the Spanish side). GADM units drawn in several polygons under one name (Indian parcels `Z..`) are one region. (c) The audit (`docs/evidence/m1_regions/`, GADM 4.1 as published, level-0 hashes equal to `config/countries.yaml`, EPSG:4326) reproduces 10 eligible regions in BRA, 3 in PRT and 6 in IND when the share is taken over the capacity of the plants with a region; with the share taken over the whole capacity of the population, as M-F7-14 defines it, Brazil has 7 (the three regions at 4.9% fall below 5% when Itaipu counts in the denominator). The definition of M-F7-14 is kept. (d) `region_gadm_level: 1` enters `config/fleet_risk.yaml` (pre-registered subset); H1 is `not_evaluable` with fewer than two eligible regions. (e) Portugal's association remains exploratory (OQ-129, L-276): the phase is still refused there until a limit is registered. (f) METHODOLOGY 6.1.0 (MINOR).

Justificativa: owner instruction of 2026-12-09. The GEM label is empty for 37 of 40 exact Portuguese plants and disagrees with the containing unit for 15 Brazilian and 16 Indian plants; GADM gives one geographic classification for the three countries and is already the administrative source of the thesis (M-F1-02, M-M2-01).

Referência: OQ-130, L-275, L-277, DEC-116, M-M1-08, M-F7-14, M-M2-01.

Fase: M1
Implementa: M-M1-08, M-F7-14
Substitui: DEC-116 (c) on the region source of Portugal

## [2026-12-09] DEC-118 - fleet_risk table schema 1.1 and GADM-only region source in the operational path

Decisão: (a) `fleet_risk` tables move from schema_version `1.0` to `1.1`: `PlantRow` gains `region_gid`, `region_status` and `region_gem` (additive, nullable or defaulted), which is a minor change by the project precedent (climate tables `1.1`, `1.2`). The meaning of `region` changes from the GEM label to the GADM unit (DEC-117); no M1 table has been written on real data and no reader of `fleet_risk` tables exists in the code (F8 does not read them; `main.py` registers the artifact with `SCHEMA_VERSION`, no longer a literal), so no migration is needed. (b) `build_fleet_risk` requires GADM polygons. The GEM label stands in for the region only with the explicit keyword `synthetic_gem_label_regions=True`, which marks `region_status = "gem_label"`, is refused together with polygons, and is never passed by `run_country`; a call with neither raises `FleetRiskError`. (c) The `H1Rule` of `core/config_schemas.py` (with `alpha`, OQ-050, METHODOLOGY 8.0.0) is the pre-registered rule of the v1 decision-stability hypothesis (`C_k`, `V_k`): it is a different object from the M1 `H1Rule` of `fleet_risk/hypotheses.py`, has no consumer in M1 and is kept unchanged.

Justificativa: owner instruction of 2026-12-09 (final review of Session 2): no silent fallback from GADM to the GEM label, and a schema version that matches the columns written.

Referência: DEC-117, M-M1-08, OQ-101, OQ-050.

Fase: M1
Implementa: M-M1-08
Substitui: none

## [2026-12-10] DEC-119 - classification of the synthetic screening evidence of H1 after DEC-117

Decisão: (a) H1 stays exploratory and descriptive. No synthetic screening method (cell permutation, Gaussian field, Moran spectral randomization and variants, Arthur's fixed-Moran's-I resampling) is used in the operational flow to compute a p-value, accept or reject H1, or produce confirmatory evidence. (b) The screening depends on the regional partition, because the simulated regional effect, the coherence `R`, the cancellation index and the eligibility of a region are functions of the region of each plant. The results obtained with the GEM `subnational_unit` are therefore **pre-DEC-117**: development history, kept unchanged, which does not validate any method quantitatively for the GADM classification. (c) Classification: Brazil power analysis with GADM, repeated (post-DEC-117 descriptive evidence; it reinforces the low discriminating capacity of the descriptive criteria under noise, 64% to 98% of the replicates against 57% to 87% with GEM regions); Arthur null for Portugal, 2 of 10 scenarios, partial (preliminary; no conclusive type I error is estimated and nothing is generalised); Brazilian spatial pilots (dev/val), Arthur for Brazil and India and the Brazilian k-nearest pilot, not repeated (pre-DEC-117 historical evidence); H2, unchanged (its statistics do not use the partition except through the Gini by region; results and conclusions preserved). (d) The results of Brazil are not generalised to Portugal or India. (e) Completing the experiments is not needed for the current V2, since H1 uses no confirmatory inference; no simulation was run and no checkpoint resumed for this decision. (f) Any future spatial inference for H1 requires a full new screening with GADM, with parameters and criteria documented beforehand. (g) METHODOLOGY 6.1.1 (PATCH): wording of M-F7-14.

Justificativa: owner instruction of 2026-12-10 (closure of Session 2): the evidence that exists must be stated for what it is, with its limits, before the next session.

Referência: DEC-115, DEC-116, DEC-117, DEC-118, OQ-128, L-274, L-278, M-F7-14, M-M1-08.

Fase: M1
Implementa: M-F7-14
Substitui: none

## [2026-12-10] DEC-120 - F6 replaces the Latin hypercube by deterministic cost scenarios (METHODOLOGY 6.2.0, M-F6-13)

Tipo: STRUCTURAL_EXTEND

Decisão: (a) F6 evaluates a fixed set of scenarios per country and technology: S00 central, S01 to S14 one at a time (capex, fixed O&M, discount rate, lifetime and degradation only on the adverse side, line cost, bay cost, grid tortuosity), S15 all favorable, S16 all adverse; 17 rows in BRA and PRT, 16 in IND (no line-cost range). (b) The summary gives the LCOE of S00, S15 and S16, eight swings (adverse minus favorable; adverse minus nominal for the two one-sided parameters) and `interaction_residual = (S16 - S15) - sum of the swings`; the envelope is deterministic and never a percentile or an interval, and is a bound only after a computational monotonicity check on the loaded ranges (a failed check refuses the range). (c) `gamma` and `eta_loss` stay at their central value in the scenarios and have a separate capacity-factor sensitivity table; the road stays outside (M-F6-10). (d) The sampler configuration, the design matrix and the quantile summaries are removed; `LCOE_TABLE_SCHEMA_VERSION` is 2.0; `config/parameters.json` is unchanged (ranges, including `discount_rate.range`, kept). (e) The nominal LCOE, the supply curves and the nominal tables of the other land scenarios reproduce the DEC-110 outputs to a relative difference of at most 5e-16 on the same F4 v2 inputs; DEC-110 stays a partially comparable historical reference (L-280). (f) `SamplerConfig`, `LCOE_QUANTILES` and the file-name tokens `p10` and `p90` of the envelope maps are kept for now so that F1 to F5 are not made stale by a change that alters no result (L-279). (g) The aggregation of national totals under S00, S15 and S16 is not defined by U-03 or M-F6-06: OQ-131.

Justificativa: owner instruction of 2026-12-10 (Session 3A.1 design, COMMAND 309 decisions D1 to D8, and the owner's verdict to keep the figure-table names): cost uncertainty shifts every cell together (U-03), so a deterministic corner and swing description is exact where monotone and needs no draws; the fingerprints of F1 to F5, `overview` and `fleet_risk` are unchanged (checked with `--plan` against HEAD for BRA, PRT and IND).

Referência: M-F6-06, M-F6-11, M-F6-13, U-03, U-09, DEC-110, OQ-131, L-279, L-280.

Fase: F6
Implementa: M-F6-13
Substitui: none (the draw machinery of F6 was never in METHODOLOGY 6.x)

## [2026-12-10] DEC-121 - sensitivity of solar and wind at the plant (METHODOLOGY 7.0.0, M-M1-02)

Tipo: STRUCTURAL_EXTEND

Decisão: (a) Hydro keeps `S_i = delta_dis_i - 1` (OQ-119, option A). (b) Solar: `S_i = delta_rsds (1 + gamma dT) - 1` with the F4 forcing of the cell of the plant. (c) Wind: `S_i = CF_member / CF_m0 - 1`, both from the F5 kernel `wind_cf_member` at the GWA pixel of the plant (A, k and air density at hub height by `resource_at_hub_height`), `m0` being dT = 0 and delta_wind = 1; `eta_loss` cancels in the ratio and is kept in the call only to reuse the kernel unchanged; `delta_wind - 1` is never used. (d) A missing input (no forcing row, a layer without value at the pixel, `CF_m0` zero) leaves `S_i` missing with a flag; nothing is imputed. The pixel evaluation was proved on synthetic fields first (`tests/unit/test_wind_plant_pixel_proof.py`).

Justificativa: owner authorization of 2026-12-10 (Session 4B, D-A1): `delta_wind` is a ratio of wind speed and the capacity factor is non-linear in it (cut-in, rated, cut-out and the Weibull shape), so `delta_wind - 1` is not the sensitivity of the capacity factor; the F5 kernel is the one the potential uses, so M1 and F5 agree by construction.

Referência: M-M1-02, M-F5-02, M-F5-03, M-F7-14, OQ-119, L-281.

Fase: M1
Implementa: M-M1-02
Substitui: none

## [2026-12-10] DEC-122 - population, coverage and components of M1 (METHODOLOGY 7.0.0, M-M1-09)

Tipo: STRUCTURAL_EXTEND

Decisão: (a) The population of every component is the units with status `operating` and exact coordinates; the other statuses are written to `fleet_risk_non_operating` and enter no statistic. (b) Coverage by count and by installed capacity for the classes `eligible`, `coordinates_not_exact`, `no_coordinates`, `no_defined_sensitivity` (and the hydro association classes). (c) The four binational hydro units with no national assignment (Panambi, Cedillo, Saucelle, Saucelle II) are `binational_unallocated` and pumped storage is `pumped_storage`; both are kept in `fleet_risk_excluded_units` with GEM's attributes and in no statistic; Itaipu and Picote keep GEM's assignment. (d) Hydro, solar and wind are independent components with status `evaluable` or `not_evaluable` and a reason; PRT and IND may have hydro `not_evaluable` (no registered limit, OQ-129, L-276) without blocking solar and wind. The 1,202 m limit of Brazil is not transferred. (e) Tables schema 2.0; `fleet_risk` reads the forcing of F4 and the resource layers of F2b, so its configuration scope, code closure and DAG position (after `technical_potential`) change.

Justificativa: owner authorization of 2026-12-10 (Session 4B, D-A3, D-A4, D-A5): a plant not in operation, or with a coordinate that is not exact, has no defensible sensitivity at its location; a binational unit cannot be assigned to one country without a rule that GEM does not give.

Referência: M-M1-01, M-M1-07, M-M1-09, OQ-129, OQ-132, L-276, L-282, L-283.

Fase: M1
Implementa: M-M1-09
Substitui: D-M1-004 in the part that refused a country without a registered limit

## [2026-12-10] DEC-123 - H1 and H2 per technology (METHODOLOGY 7.0.0, M-F7-14)

Tipo: STRUCTURAL_EXTEND

Decisão: H1 and H2 are evaluated per country and technology with no aggregate across technologies. H2 keeps its approved structure: the top `ceil(0.20 N)` robust-negative eligible plants of the component by `L_i`, `ts >= 0.60`, `ts - tc >= 0.20`, `min_plants = 20`, in 2/3 of the combinations; hydro also requires a reliable association. The prevalence of robust-negative plants among the eligible ones is reported as descriptive and is not a criterion. H1 stays exploratory (no p-value). No threshold is created or lowered; a technology with fewer plants or regions is `not_evaluable`. D-M1-005 and D-M1-008 stay valid for hydro.

Justificativa: owner approval of 2026-12-10 (faithful H2 adaptation): a threshold written for the hydro fleet is not reinterpreted, and technologies with different resources must not offset one another.

Referência: M-F7-14, D-M1-005, D-M1-008, DEC-114, DEC-115, L-281.

Fase: M1
Implementa: M-F7-14
Substitui: none

## [2026-12-10] DEC-124 - operational data of M1 (no methodology change)

Tipo: DATA_CONTRACT

Decisão: (a) `raw/gem_canonical_v2/` is the operational canonical table of M1 (the builder default and the documents are corrected); `raw/gem_canonical/` is legacy and is not read. (b) `outputs/<ISO>` is the official destination of the pipeline; `outputs_f4v2` is the historical DEC-110 reference and is never moved, copied or overwritten. (c) `qtot` is not used by M1: the files are preserved and marked unused and unverified. (d) The 135 future `dis` products (45 global files, `docs/evidence/2015soc_acquisition/future_dis_references.csv`) are verified by hash only; the verification of their values is a gate before `prereg-v2` (OQ-133).

Justificativa: owner authorization of 2026-12-10 (Session 4B, D-A7, D-A9 and the data rules): a hash proves that a file is the one acquired, not that its values are physically sound.

Referência: M-M1-01, M-F4-03, OQ-133, L-284.

Fase: M1
Implementa: M-M1-01
Substitui: none

---

## [2026-12-10] DEC-125 - reference energy and equivalent energy variation of M2 (METHODOLOGY 8.0.0, M-M2-01, M-M2-05)

Tipo: METHODOLOGY_REVISION

Descrição: M2 builds a modelled reference energy `E_ref,i = P_i CF_m0,i 8760` for solar and wind (`CF_m0` of the F5 reference member at the unit: solar `PVOUT / 24`, wind the F5 kernel at the GWA pixel) and the equivalent energy variation `dE_i,m = E_ref,i S_i,m`, with `S_i,m` of M1. The values are modelled energies of a static counterfactual, never an observed or forecast generation. M1, F5 and F6 are not modified. Hydro: M1 keeps the discharge sensitivity; a separate proportional energy indicator exists only with an official source (plant-level preferred; a national mean is a Tier 3 proxy), never in the main total, reported with and without; with no source hydro stays in M1.

Justificativa: owner decision of 2026-12-10 (Session 5A, option B with reservations). M-M2-01 asked for the sum of the M1 change of generation, but M1 produces no generation (M-M1-02, D-M1-003) and forbids combining components (M-M1-09); a gap in energy needs a reference energy, built inside M2.

Referência: M-M1-02, M-M1-09, M-F5-02, M-F5-03, L-285, L-286, L-289, OQ-137.

Fase: M2
Implementa: M-M2-01, M-M2-05
Substitui: none

---

## [2026-12-10] DEC-126 - nested fleet scenarios of M2 (METHODOLOGY 8.0.0, M-M2-03)

Tipo: METHODOLOGY_REVISION

Descrição: deterministic nested scenarios F0 (operating), F1 (+ construction), F2 (+ pre-construction), F3 (+ announced). `cancelled`, `shelved`, `mothballed`, `retired` and the `inferred` statuses are in no scenario and stay in the inventory. Deduplication by the stable unit id of GEM, without removing distinct generating units; an id with conflicting attributes is reported and left out of every scenario. The same formulas and kernels of M1 apply to a planned unit with exact coordinates and valid inputs; planned units never enter the operating population of M1. No probability of realisation is attached (a historical calibration of GEM transitions is future research, with no arbitrary value). The planned capacity is not subtracted from the F5 and F6 potential until an audit of overlap, capacity, footprint and potential accounting finds a consistent basis; supply and potential stay separate products (OQ-136).

Justificativa: owner decision of 2026-12-10; a protocol, not a value, is registered where the data to calibrate a probability do not exist.

Referência: M-M1-01, M-M2-03, L-287, OQ-136.

Fase: M2
Implementa: M-M2-03
Substitui: none

---

## [2026-12-10] DEC-127 - demand of M2 (METHODOLOGY 8.0.0, M-M2-04)

Tipo: METHODOLOGY_REVISION

Descrição: the main scenario is `supply_only_counterfactual` (reference demand equal to the reference energy; the gap is the supply lost; not a demand forecast). The official plans (BRA EPE PDE 2036, PRT DGEG RMSA-E 2025, IND CEA 20th EPS while the 21st EPS is in preparation) are a national context that keeps variable, unit, scenario, year and accounting boundary (total consumption, grid-supplied consumption, self-generation); they are not extrapolated to 2041-2070, not allocated to regions, not combined across boundaries, and no gap is computed against them. The SSP-consistent demand of the IAM databases is outside the main method. The consultation of the complete official documents and the ingestion of their figures were not done in Session 5B (no acquisition was authorized): the schema, the validation and the tests exist and the rows are absent (OQ-138).

Justificativa: owner decision of 2026-12-10; the horizons of the plans end before 2041 and their accounting boundaries are not harmonised.

Referência: M-M2-04, L-288, OQ-138.

Fase: M2
Implementa: M-M2-04
Substitui: none

---

## [2026-12-10] DEC-128 - regional classes and quantities of H3 (METHODOLOGY 8.0.0, M-M2-02, M-M2-06)

Tipo: METHODOLOGY_REVISION

Descrição: the regional class is the robust sign of `S_region` over the members (at least 2/3, U-09): `favourable`, `adverse` or `indeterminate`; `indeterminate` is never called low risk, whose definition belongs to the design of M3 (Session 6A, OQ-134). The coverage `C_m = E_potential,favourable,m / Gap_m` has sufficiency at `C_m >= 1` for a positive gap and `not_applicable_zero_gap` for a zero gap. The cost ratio `rho` is reported as a continuous value with no threshold; `rho < 1` raises an audit of comparability and implementation and is not clipped; the envelope of F6 is not a threshold. Gross losses, gross gains, net, regional deficits and national deficit are all kept; gains never hide the deficits of other regions. H3 has descriptive energy-sufficiency results and no binary verdict until the definition of low risk and the cost premium are approved (OQ-134, OQ-135).

Justificativa: owner decision of 2026-12-10; no threshold is invented.

Referência: M-M2-02, M-M2-06, M-F7-14, U-09, OQ-134, OQ-135.

Fase: M2
Implementa: M-M2-02, M-M2-06
Substitui: none

---

## [2026-12-10] DEC-129 - reference year of the fleet (METHODOLOGY 8.0.0, M-M2-03)

Tipo: METHODOLOGY_REVISION

Descrição: option R1: the operating fleet of the GEM snapshot of September 2026 under the climate of 2041-2070. It is a static counterfactual of the reference fleet, not a forecast of the future fleet; F1 to F3 are the separate scenarios of incorporation of planned projects.

Justificativa: owner decision of 2026-12-10; it needs no new data and keeps the population of M1.

Referência: M-M2-03, L-287.

Fase: M2
Implementa: M-M2-03
Substitui: none

## [2026-12-10] DEC-130 - acceptance of M1 and M2 as implemented and synthetically tested (METHODOLOGY 9.0.0, M-M3-01)

Tipo: METHODOLOGY_REVISION

Descrição: decision D0 of Session 6B. M1 (`e14cbbb`) and M2 (`c8d6c9c`) are accepted as implemented and synthetically tested, so that M3 can be built on their outputs. They are not empirically validated and no real run exists before `prereg-v2`.

Justificativa: owner approval of 2026-12-10 (Session 6B). The status vocabulary keeps the two apart: `built_pending_conformance` is the nearest valid state.

Referência: M-M3-01, STATUS.

Fase: M3
Implementa: M-M3-01
Substitui: none

## [2026-12-10] DEC-131 - selection rules B0 and I and one solution per member (METHODOLOGY 9.0.0, M-M3-01)

Tipo: METHODOLOGY_REVISION

Descrição: decisions D1, D2 and D17. B0 is the mandatory least-cost baseline: sort the candidate atoms by ascending LCOE with the tie-break `(LCOE, atom_id)` and fill fractionally up to the target energy, separately for each member, country, fleet scenario, cost scenario, land scenario and pooling mode. I repeats B0 on the atoms of regions that M2 classifies `favourable` for the technology; it is a geographic restriction, not a risk function. Each of the 15 members has its own solution and there is no common portfolio. No epsilon-constraint, weighted sum, CVaR, mean-variance, minimax regret, robust-optimisation budget or MGA is a decision rule, and no external solver is used.

Justificativa: with one coverage constraint the problem is a fractional knapsack whose optimum is the sorted fill, so it is analytically testable and needs no weight or threshold that has no source. I is a subset of B0, hence `rho >= 1` at the same energy is a theorem.

Referência: M-M3-01, U-09, OQ-122.

Fase: M3
Implementa: M-M3-01
Substitui: none

## [2026-12-10] DEC-132 - spatial unit of M3 (METHODOLOGY 9.0.0, M-M3-06)

Tipo: METHODOLOGY_REVISION

Descrição: decision D3. Cost and potential stay at 0.05 degrees; the climate dependence respects the native 0.5 degree lattice of ISIMIP3b. No single `native_block_id` is invented: the table records the native cell ids, the bilinear weights, a deterministic climate-support id, the GADM region and the 0.05 degree cell. The numbers of 0.05 degree cells and of native cells and their ratio are reported, and no statistical inference is made on fine cell counts.

Justificativa: F4 interpolates the native grid bilinearly, so neighbouring 0.05 degree cells are not independent (each combines up to four native cells).

Referência: M-M3-06, M-F4, L-294.

Fase: M3
Implementa: M-M3-06
Substitui: none

## [2026-12-10] DEC-133 - regional adapter, classes and support (METHODOLOGY 9.0.0, M-M3-06)

Tipo: METHODOLOGY_REVISION

Descrição: decisions D4 and D16. The adapter lives in `adaptive_expansion`, consumes F5, M1 and M2 and does not modify M2. A cell is assigned to its GADM level 1 region by the cell centre (point in polygon, the policy of M1); an ambiguous or unmatched cell is not assigned. M2 classes and support flags are reused; `k` and `q` are not invented. A region with no eligible plant is `no_fleet_support`; a row without class or an unassigned cell is `class_unavailable`.

Justificativa: the support criteria are already decided in M2 (DEC-128); a second criterion would be a new threshold without a source.

Referência: M-M3-06, DEC-128, OQ-132.

Fase: M3
Implementa: M-M3-06
Substitui: none

## [2026-12-10] DEC-134 - overlap of the fleet and the potential (METHODOLOGY 9.0.0, M-M3-06)

Tipo: METHODOLOGY_REVISION

Descrição: decision D5. F3, F5 and F6 do not read any fleet table (tested), so the F5 potential is `gross_technical_potential`. M3 identifies the cells that hold located units of each nested scenario using the contractual outputs of M1 only, with the states `gross_potential`, `overlap_identified`, `net_new_potential_verified` and `net_new_potential_not_evaluable`. It never subtracts MW from MWh, never assumes that a point plant fills the 0.05 degree cell and does not choose among the treatments T-a, T-b and T-c.

Justificativa: a net potential is not proven by the available data (the capacity of a plant against the potential of a cell have different units and footprints).

Referência: M-M3-06, V-06, OQ-136.

Fase: M3
Implementa: M-M3-06
Substitui: none

## [2026-12-10] DEC-135 - coverage of the gap and uncovered energy (METHODOLOGY 9.0.0, M-M3-02)

Tipo: METHODOLOGY_REVISION

Descrição: decision D8. The cover is lexicographic: first maximise the covered energy up to `min(gap, reachable potential)`, then minimise the cost. The tables report the original gap, the covered and uncovered energy, the available potential, the saturated candidates and a status (`zero_gap`, `fully_covered`, `partially_covered`, `uncoverable`, `not_evaluable`) per member, region, country and technology group. There is no value of lost load and no monetary penalty; the uncovered energy stays in MWh/yr.

Justificativa: a price for unserved energy has no documented primary source in the scope of the thesis.

Referência: M-M3-02, OQ-137.

Fase: M3
Implementa: M-M3-02
Substitui: none

## [2026-12-10] DEC-136 - pooling (METHODOLOGY 9.0.0, M-M3-02)

Tipo: METHODOLOGY_REVISION

Descrição: decision D9. P0: each region covers its own deficit with its own candidates (the main, conservative result). P1: national pooling, labelled `copper_plate_pooling_hypothesis`. The transfers that P1 implies are a diagnostic table (`m3_transfers`) under the proportional-allocation convention and are not a physical flow. P0 is always reported beside P1; P2 is out of scope.

Justificativa: the regional deficits add to at least the national deficit (no netting), so pooling is an assumption on the network that the method does not model.

Referência: M-M3-02, M-M2-01.

Fase: M3
Implementa: M-M3-02
Substitui: none

## [2026-12-10] DEC-137 - rho and comparability, cost metric (METHODOLOGY 9.0.0, M-M3-03)

Tipo: METHODOLOGY_REVISION

Descrição: decisions D10 and D11. `rho` is the cost of I over the cost of B0 at the same covered energy: when I covers less than B0, B0 is recomputed for exactly the energy that I covered and the extra uncovered energy of I is reported apart. It is reported continuously per member, scenario, rule and pooling, with the individual values, the median, the worst case, the range and an optional descriptive grid, and no binary verdict and no chosen `delta` (OQ-135 stays open). `rho >= 1` holds mathematically; `rho < 1` triggers a comparability audit; with zero covered energy `rho` is `not_applicable`, never infinite. The cost is the LCOE-weighted annual energy cost (LCOE times first-year energy), a comparative metric and not a financial cost.

Justificativa: the F6 envelope is a range of cost scenarios and not a tolerance on `rho`.

Referência: M-M3-03, M-F6-13, OQ-135.

Fase: M3
Implementa: M-M3-03
Substitui: none

## [2026-12-10] DEC-138 - H4 as the cost of the same gap (METHODOLOGY 9.0.0, M-M3-04)

Tipo: METHODOLOGY_REVISION

Descrição: decision D12. H4-B is the primary comparison: the cost of covering the same future gap with the potential and the LCOE of the future member against those of the reference member `m0`. If the reference cannot cover it the status is `not_comparable` or `uncoverable`. H4-A (levels of cost, coverage and deficit) is complementary context. The decomposition separates the potential effect, the cost effect and an interaction residual. No future-to-reference ratio is invented when the reference gap is zero, and a larger gap is not confused with a higher unit cost.

Justificativa: under the supply-only counterfactual the reference gap is zero by construction, so a ratio of gaps is undefined.

Referência: M-M3-04, H4.

Fase: M3
Implementa: M-M3-04
Substitui: none

## [2026-12-10] DEC-139 - H5 channels and coverage reporting (METHODOLOGY 9.0.0, M-M3-05)

Tipo: METHODOLOGY_REVISION

Descrição: decisions D14 and D15. H5 keeps two channels apart. Technological: for solar and wind the median gross loss in energy; for hydro the prevalence of robustly negative capacity as a separate exposure metric, never summed or compared with MWh. Climatic C1: solar decomposes radiation and temperature from the M1 equation with a check of the positive domain; wind reports factor-level effects (a per-cell energy decomposition needs Weibull parameters that F5 does not keep per cell); hydro uses the discharge channel. C2 and C3 stay context. H5 is reported before and after the selection and for B0 against I, descriptively across BRA, PRT and IND, with no statistics. No new minimum coverage threshold is created: denominators, units, capacity, F4 coverage, the number of source climate cells and the `not_evaluable` components are reported.

Justificativa: a minimum coverage has no primary source (OQ-132 stays open).

Referência: M-M3-05, H5, OQ-132, L-293.

Fase: M3
Implementa: M-M3-05
Substitui: none

## [2026-12-10] DEC-140 - demand of the optimisation (METHODOLOGY 9.0.0, M-M3-02)

Tipo: METHODOLOGY_REVISION

Descrição: decision D13. The D3 `supply_only_counterfactual` demand stays the demand of M3. The official plans (D1) remain national context only and never enter the optimisation (OQ-138 stays open).

Justificativa: the official figures are not harmonised with the boundary of the modelled energy (DEC-127).

Referência: M-M3-02, DEC-127, OQ-138.

Fase: M3
Implementa: M-M3-02
Substitui: none

## [2026-12-10] DEC-141 - no `low_risk` and the circularity of the selection (METHODOLOGY 9.0.0, M-M3-01)

Tipo: METHODOLOGY_REVISION

Descrição: decisions D6 and D7. `low_risk` is not defined: the classes `favourable`, `adverse`, `indeterminate`, `no_fleet_support` and `class_unavailable` are preserved and none of the last four is ever treated as favourable. The result is descriptive and conditioned on the same ensemble that classified the regions, and this selection bias is documented. H3 is descriptive for the favourable regions. A leave-one-GCM-out run is a possible supplementary diagnostic and is not implemented as a rule.

Justificativa: the definition of low risk needs a threshold with no source (OQ-134 stays open with a scope limitation).

Referência: M-M3-01, H3, OQ-134, L-295.

Fase: M3
Implementa: M-M3-01
Substitui: none

## [2026-12-10] DEC-142 - no external solver (METHODOLOGY 9.0.0, M-M3-01)

Tipo: METHODOLOGY_REVISION

Descrição: decision D17. B0 and I are solved by deterministic sorting and fractional filling. No solver dependency is added to the project.

Justificativa: the problem has a closed-form optimum (DEC-131), so a solver would add a dependency and no information.

Referência: M-M3-01.

Fase: M3
Implementa: M-M3-01
Substitui: none

## [2026-12-13] DEC-143 - scope closure of the M2 and M3 open items (Session 6B.1)

Tipo: STRUCTURAL_PRESERVE

Descrição: by the owner's order of Session 6B.1, with no change of method or code: OQ-122 (extremes stay context), OQ-134 (no `low_risk`), OQ-135 (`rho` with no threshold), OQ-137 (no hydro energy conversion) and OQ-138 (D3 demand; official plans not ingested) are closed with scope limitation. The fleet overlap part of OQ-136 is closed with the same limitation (gross potential, four overlap states, no net claim); OQ-136 stays open only for the `C_m` that no phase writes. The reopening criterion of each item is in its row of `docs/OPEN_QUESTIONS.md`.

Justificativa: each closed item would need a threshold, a metric or a data source that does not exist in v2.

Referência: DEC-131, DEC-134, DEC-137, DEC-139, DEC-140, DEC-141, L-288, L-289, L-292, L-295, L-296, L-297.

Fase: M3
Implementa: M-M3-01
Substitui: none

## [2026-12-13] DEC-144 - C_m of H3 in M3 (METHODOLOGY 10.0.0, M-M3-07)

Tipo: METHODOLOGY_REVISION

Descrição: by the owner's order of Session 6B.2, M3 writes `m3_h3_coverage` (schema 1.1) from the deficits of M2 and the F5 potential, with P0 as the main result and P1 as a copper-plate hypothesis. The denominator is the sum of the regional `solar_wind` deficits, not the netted national deficit of M-M2-06, which is reported beside it. The M2 code and tables do not change. OQ-136 is closed: the coverage is implemented and tested on synthetic inputs; the potential stays gross and the fleet overlap unresolved (L-292), and the two technologies are summed on independently computed potentials (L-298).

Justificativa: a netted denominator would let the gain of one region hide the deficit of another, which P0 forbids, and M3 already holds the regional potential, so M2 does not need to change.

Referência: M-M3-07, M-M2-06, DEC-128, DEC-143, L-291, L-292, L-298.

Fase: M3
Implementa: M-M3-07
Substitui: none

## [2026-12-13] DEC-145 - value validation of the 135 future dis products (OQ-133 closed)

Tipo: DATA_CONTRACT

Decisão: the value validation of the 135 future `dis` products is complete. Each product was compared with the official ISIMIP server cut-out of its global file, over the same bounding box, after the catalogue sha512 of that file was checked against the acquisition plan: 135 of 135 EQUAL, 45 of 45 global files, 527,604,840 values, 0 differences. The full download of the 45 global files (11.66 GB) was not needed. OQ-133 is closed.

Justificativa: owner authorization of Session 6B.2 (remote cut-out with a pilot, full download only when needed). The pilot returned values identical to the local product. A cut-out has no catalogue checksum, which L-284 declares.

Referência: M-M1-01, M-F4-03, DEC-124, L-284; `docs/evidence/2015soc_acquisition/future_value_verification.md`.

Fase: M1
Implementa: M-M1-01
Substitui: item (d) of DEC-124

## [2026-12-13] DEC-146 - computational and presentation fingerprints are separated (A-02)

Tipo: ARCHITECTURE

Decisão: (a) no computational phase hashes a figure or `viz` module: the roots of F3, F4 and F6 list their numeric modules and the F4 map builders moved to `maps.py` of each chain. (b) A drawing phase hashes only its own rows of the figure table. (c) The ISIMIP3b chain enters the code fingerprint of `climate_forcing` and `hazard_context`, and the acquisition keys it reads enter their configuration fingerprint; before, no change of that chain staled any phase. (d) Figure type 28 is `envlow` and `envhigh`; `p10`, `p50` and `p90` are no longer operational; historical files, manifests and the legacy validator are unchanged. (e) The `code_fingerprint` of `land_eligibility`, `overview` and `potential_maps` of the three 0.05 degree manifests was rewritten under proof; `hazard_context`, `climate_forcing`, `climate_maps` and `lcoe_maps` run again. (f) Three invariant tests of F4 v2 now name the fingerprint registries and the v2 `maps` module.

Justificativa: owner authorization of Session 6C. A change of a label or of a figure must not stale a numeric result, and no code that can change a result may be outside the fingerprint.

Referência: A-02, M-F4-01, M-F6-13, D-F6-036, L-279; `docs/evidence/infrastructure/fingerprint_split_6c.md`.

Fase: core
Implementa: A-02
Substitui: item of D-F6-036 that deferred the rename of the envelope tokens

## [2026-12-13] DEC-147 - the definition of the official climate products is pre-registered (M-F7-13)

Tipo: ARCHITECTURE

Decisão: (a) the pre-registered subset (`SUBSET_VERSION` 4) takes from the acquisition configuration the simulation round, the climate and hydrological models, the scenarios, the variables, the windows, the box of the country and the acquisition manifest: file name and `manifest_pin` (schema version, number of entries, SHA-256 of the canonical content of the entries). (b) Local paths, access times, URLs, server addresses, layout, plan file and download settings are in neither the selectors nor the hash. (c) On a real country the guard of the decision phases also refuses when the manifest on disk is absent or is not the pinned one; `preregistration_digest.py` refuses to print the tag message in the same cases. (d) `manifest_pin` is in the configuration fingerprint of `climate_forcing` and `hazard_context`. (e) The 0.1 degree manifests are not rebaselined: no phase or product of F1 to F7 at 0.05 degree reads them (V-07 reads the 0.1 degree tables through its own scripts, and its rerun reexecutes what changed).

Justificativa: owner instruction of the closing of Session 6C: models, scenarios, windows and the identity, version and hash of the manifest cannot change in silence after the registration.

Referência: M-F7-13, A-14, S-04, S-05, V-07; D-core-059, L-299. No methodology item changes; METHODOLOGY stays 11.0.0.

Fase: core
Implementa: M-F7-13
Substitui: none

## [2026-12-13] DEC-148 - F4 verifies the content of the files it consumes (M-F4-08)

Tipo: DATA_CONTRACT

Decisão: (a) `climate_forcing`, `hazard_context` and `hydrology_forcing` compute the SHA-256 of every ISIMIP3b file they consume before computing anything and compare it with the acquisition manifests or the hazard registry; absent, different or unrecorded stops the build. (b) On a real country `climate_forcing` and `hydrology_forcing` also refuse an `isimip3b_v2_manifest.json` that is not the pinned one. (c) The pre-registered subset, `SUBSET_VERSION` 4, `manifest_pin` and the manifests are unchanged. (d) `core.preregistration` is infrastructure of the run and enters no code fingerprint. (e) Pinning the hazard registry and the 2015soc manifest would change the pre-registration and is not done (OQ-139).

Justificativa: the guard of M-F7-13 compares what the manifest records and F4 compared file sizes, so a file altered at the same size passed with the pinned manifest (L-299); owner instruction of Session 6D.

Referência: M-F4-08, M-F7-13, A-02; D-F4-019, D-core-060, L-299, L-300, OQ-139. METHODOLOGY 11.1.0.

## [2026-12-14] DEC-149 - pre-registered subset version 5 and input gate of a resume (OQ-139 closed)

Tipo: DATA_CONTRACT

Decisão: (a) `SUBSET_VERSION` 5 adds to the subset the identity of the 2015soc manifest (90 entries) and of the hazard registry (120 entries), the SHA-256 of the ERA5 gust file of BRA, IND and PRT, and `gcm_ensemble.wind_ratio_neighbourhood_cells`, `gcm_ensemble.hazard_windows_available` and `hazard_indicators`; the guard checks each record. (b) `PhaseSpec.input_gate`: `climate_forcing`, `hazard_context` (ISIMIP3b chain) and `hydrology_forcing` verify the SHA-256 of their consumed files before a resume or a revalidation; `--plan` reports `resume_pending_input_check`. (c) The new pins enter the configuration fingerprint of `hazard_context` and `hydrology_forcing`, so a new pin executes the phase again. (d) Version 4 (commit d235e4c) is kept as evidence in `docs/evidence/infrastructure/prereg_subset_v5.md`. No data, manifest or output changes; no digest is registered.

Justificativa: owner approval of 2026-12-14 (version 5 with ERA5; gate on the three climate phases); the two records and the gust file were outside the pin and a resumed phase did not read its raw files (L-300).

Referência: M-F4-08, M-F7-13; D-F4-020, D-core-061, L-300, OQ-139, OQ-140. METHODOLOGY 11.2.0.

## [2026-12-14] DEC-150 - input manifests, integrity gate and subset version 6 (OQ-140 closed)

Tipo: DATA_CONTRACT

Decisão: (a) `config/raw_inputs/{common,BRA,IND,PRT,documents}.json` lists the non-climate inputs with SHA-256, class, consumers and hash origin (`historical` or `prospective`; prospective is never reclassified). (b) `core.input_integrity` verifies them before any phase; `--official` (implied by `--real-run`, F6 onwards and the decision phases) reads every file, climate files included; other runs may reuse a hash by metadata; `--plan` reports `resume_pending_input_check`. (c) `SUBSET_VERSION` 6 adds `raw_inputs:{common,<ISO>,documents}`; `preregistration_digest.py` verifies every input before it computes. (d) CMIP6: the registry and six historical/tas crops are hashed, the 72 global files checked for presence; a future reader of their content must list and hash them. (e) W5E5 `tasmax` is not consumed; the 176 provenance documents are recorded, not gated. (f) Synthetic countries are exempt. (g) The gate and the manifests enter no code or configuration fingerprint. No data, output or earlier manifest changes; no digest is registered.

Justificativa: owner approval of the OQ-140 proposal (2026-12-14); the audit found no divergence from the recorded hashes and inputs that were neither pinned nor verified on resume (L-300).

Referência: M-F4-09, M-F7-13; D-core-062, L-300 to L-307. METHODOLOGY 11.3.0.

## [2026-12-14] DEC-151 - H3, H4 and H5 are descriptive; order of Sessions 7A and 7B (METHODOLOGY 11.4.0, M-F7-16)

Tipo: METHODOLOGY_REVISION

Decisão: (a) H3 reports `C_m` and `rho` continuously, P0 as the main result and P1 as the conditional scenario, with no new sufficiency threshold and no binary verdict. (b) H4 is descriptive: H4-B primary, H4-A context, positive, negative and `not_comparable` members apart; the 2/3 agreement of U-09 is not applied as a confirmation rule (the alternative was considered and not adopted in v2). (c) H5 is descriptive, without inferential statistics or ranking of causal dominance. (d) Session 7A builds F7, the text of `prereg-v2` and the candidate digest; Session 7B is the owner's review, the annotated tag, the push and its check. (e) M1, M2 and M3 enter the pre-registration as `built_pending_conformance`: implemented and tested with synthetic data, no empirical run, empirical conformance pending. (f) The review of the OQ-140 implementation is complete; L-307 is to be resolved before the definitive digest.

Justificativa: owner decisions of 2026-12-14 (D1, D4, D5).

Referência: M-F7-16, M-F7-14, M-M3-03, M-M3-04, M-M3-05, M-M3-07, A-14; L-291 to L-298, L-307; DEC-128, DEC-138, DEC-139, DEC-143, DEC-144.

## [2026-12-14] DEC-152 - F7 is a synthesis of persisted tables (METHODOLOGY 12.0.0, M-F7-01)

Tipo: METHODOLOGY_REVISION

Decisão: (a) F7 reads the tables of F5, M1, M2 and M3 and recomputes nothing; F6 enters only through the costs of M3 and their provenance, with no national cost total while OQ-131 is open. (b) Closed metric catalogue with a justified direction of adversity or none; per-member table and ensemble summary; states preserved; no probability. (c) Costs summarised only for the same coverage target; `rho` of H3 reported as the largest observed restriction premium. (d) M3 writes the `after_selection` rows of a fleet scenario with no selection as null with state `no_selection` (m3 schema 1.2) instead of omitting them.

Justificativa: owner decisions of 2026-12-14 (D2 and the omitted H5 rows).

Referência: M-F7-01, M-F7-16, M-M3-05; D-F7-001; L-308.

## [2026-12-14] DEC-153 - Pre-registered subset version 7: code, configuration and environment (METHODOLOGY 12.1.0, M-F7-13)

Tipo: METHODOLOGY_REVISION

Decisão: (a) the digest covers the configuration and code fingerprints of every scientific phase, the orchestration (`main.py`, the unreached modules, the maintenance scripts), the generator, the extra configuration files, `config/hypotheses.yaml` and the environment; coverage is fail-closed (a test requires every module, config file and maintenance script to be covered or declared outside). (b) The project algorithms are used; no new fingerprint. (c) Version 6 stays computable for technical comparison only; it was never registered and `prereg-v1` is untouched. (d) No digest without `requirements.lock`. (e) The date 2026-12-15 written with DEC-152 and METHODOLOGY 12.0.0 was wrong and is corrected to 2026-12-14.

Justificativa: owner decisions of 2026-12-14 (D3: the digest shall report any divergence in frozen data, code or configuration; orchestration coverage not limited to `main.py`; authorization of the date correction).

Referência: M-F7-13, A-14; D-core-064; L-309; `docs/evidence/infrastructure/prereg_subset_v7.md`.

Complemento (owner review of the version 7 digest, 2026-12-14): (f) the official scope is frozen in `config/official_scope.yaml`; countries, target phases and rerun phases of an invocation stay operational; a partial execution is never a complete official round (`official_round.json`). (g) `memory.max_batch_gb` and `config/memory_budget.json` stay outside the digest, on the evidence of the invariance tests, and are recorded in the round declaration. (h) `code:entry_point` leaves out what only draws. (i) The project `.venv` is the official environment of v2; `requirements.lock` records it and a difference from it refuses the digest. F7 gains no `requires` on `external_validation`, which stays a sink (D-F7b-005).

## [2026-12-14] DEC-154 - Closing of the official round, official F7 copies and execution provenance (METHODOLOGY 12.1.0)

Tipo: METHODOLOGY_REVISION

Decisão: (a) `official_round.complete: true` is written only by the finalizer (`core/official_scope.py`), after it checks countries, phases, manifests, fingerprints, artifact hashes, the matrix of members and scenarios, the digest of each country and the absence of errors and refusals. (b) F7 products are `provisional` and `official_eligible: false`; the finalizer copies them to `official/<invocation_id>/`, never overwritten by a later run. (c) F8 shall refuse official publication while the declaration is incomplete; implemented and validated in Session 9. (d) The memory settings in use are recorded per country and phase. (e) `requirements.lock` carries SHA-256 hashes and the reconstruction of the official environment from it is demonstrated; downloads were authorized for Python software dependencies only.

Justificativa: owner decisions of 2026-12-14 (closing of Session 7A).

Referência: M-F7-13, M-F7-01; D-core-065, D-F7-002; L-309, L-310; `docs/evidence/infrastructure/prereg_subset_v7.md`.

## [2026-12-14] DEC-155 - Approval of the prereg-v2 text and candidate digest; full re-execution in the official round

Tipo: OWNER_DECISION

Decisão: (a) the owner approved the text of `docs/prereg/prereg-v2.md` and the candidate digest of subset version 7 (aggregate `2af14543d6d7456b80d113946a2b53179cb7e34576d09cb390145724ef64cf9b`). (b) The phases that would be resumed are re-executed in the official round with `--rerun` (L-311); the command names all 16 phases of the official scope. The tag is not created by this entry.

Justificativa: owner decision of 2026-12-14.

Referência: M-F7-13, A-14; L-311; `docs/prereg/prereg-v2.md` section 12.

## [2026-12-14] DEC-156 - Tag prereg-v2 registered

Tipo: OWNER_DECISION

Decisão: with the owner's authorization, the annotated tag `prereg-v2` was created on commit `53e72fc38e33b26b23fc5fb05ba26454d0874cd5` and pushed, with the digest of subset version 7 (aggregate `2af14543d6d7456b80d113946a2b53179cb7e34576d09cb390145724ef64cf9b`). From now on a change to a selector of the digest is a deviation that needs the owner's verdict (M-F7-13). No real analysis, release or deposit was made.

Justificativa: owner authorization of 2026-12-14.

Referência: M-F7-13, A-14; DEC-155; `docs/evidence/infrastructure/prereg_subset_v7.md`.

## [2026-12-14] DEC-157 - Official invocation of the round: visual targets, country order, RAM gate and memory cap of potential_maps

Tipo: OWNER_DECISION

Decisão: (a) the official invocation adds `climate_maps`, `lcoe_maps`, `overview` and `potential_maps` to the targets of `docs/prereg/prereg-v2.md` section 12 and runs the countries in the order PRT, IND, BRA; the 16 phases of `--rerun` (DEC-155) and F8's exclusion stay. (b) The outputs that the round overwrites are copied and verified by SHA-256 before it. (c) The round starts with the free memory and disk the machine has; no minimum free RAM is required. (d) The memory caps stay on; the cap of `potential_maps` follows its rule from the BRA peak of 2,778 MB (3,520 MB).

Justificativa: owner approval of the revised Session 8A plan of 2026-12-14. The maps changed code in Session 6C; the selection of targets and countries and `config/memory_budget.json` are outside the pre-registered digest (L-309).

Referência: M-F7-13; DEC-146, DEC-155, L-309, L-311.

## [2026-12-15] DEC-158 - M3 H5 components as a closed matrix; amendment `prereg-v2-a1` of the registration (OQ-141 closed)

Tipo: OWNER_DECISION

Decisão: (a) Option A of OQ-141, with the state `no_selection`: M3 writes the two climatic components of each technology for every member, fleet scenario, rule and stage; a technology with no selected atom has null values and status `no_selection`, unusable or absent factors have status `not_evaluable`; no state is a component name; the fallback component `radiation_temperature` is removed (D-M3-008). F7 is unchanged and keeps its strict matrix (no option B). (b) The change of `src` moves `code:adaptive_expansion` and the dependent keys of the digest of the three countries: a declared deviation from the tag `prereg-v2`, which is never moved or replaced. It is registered by a new annotated tag `prereg-v2-a1` (text: `docs/prereg/prereg-v2-a1.md`), which `core/preregistration.py:resolve_tag_name` makes the registration while it exists (the highest `prereg-v2-a<N>`); the guard, the finalizer and the digest script read it. (c) The official round of 2026-12-15 stopped at the F7 of PRT; its products are not official and the round is started again with the invocation of DEC-157, re-executing the 16 phases (DEC-155). (d) The owner authorized, in the same message, the implementation, the commit, the CI, the amendment tag with the new digest and the new official round without a further stop.

Justificativa: the contract of F7 requires every combination to hold the whole member matrix; the PRT M3 (46 of 120 solar cells without a solar atom) did not. Nothing calculable changes: no value, formula or selection of M3 is different, and the H1 to H4 tables are the same; only the rows of H5 that were not evaluable change name and state. The technological components of an empty selection keep the arithmetic zero (L-312).

Referência: M-F7-13, M-M3-05, A-14; DEC-139, DEC-155, DEC-156, DEC-157; OQ-141 (resolved); L-312. METHODOLOGY is not edited: the amendment procedure of M-F7-13 awaits the owner's wording.


## [2026-12-15] DEC-159 - M3 memory: atoms in blocks per member; amendment `prereg-v2-a2` of the registration

Decisão: (a) The owner decided to correct the memory of M3 by processing in blocks per member (message of 2026-12-15), after the IND M3 peaked at 4,404 MB with the BRA tables about four times larger. (b) `adaptive_expansion/pipeline.py` builds the atom id and each (land scenario, member) block on demand and digests by chunks (D-M3-009); no value, formula, selection or row changes. (c) The code is digested by `code:adaptive_expansion` and `code:generator`, so the registration is amended: annotated tag `prereg-v2-a2` on commit `b382b097d71d91fda329cfbcb1ea50902bd8304c` (text: `docs/prereg/prereg-v2-a2.md`), which supersedes `prereg-v2-a1` in `resolve_tag_name`. (d) The round of 2026-12-15 had produced no official product and is started again (DEC-155, DEC-157).

Justificativa: the BRA M3 would need more RAM than the machine holds; the change is a re-implementation with identical tables and digests (tested against the former formula and on a synthetic country).

Referência: M-F7-13, M-M3-05; DEC-155, DEC-157, DEC-158; D-M3-009.


## [2026-12-16] DEC-160 - Hydro applicability by country; OQ-142 closed with scope limitation; finalizer matrix per country (amendment `prereg-v2-a3`, post-round)

Decisão: (a) In v2 the hydro component of the fleet is evaluated in BRA and stays `not_evaluable` (reason `no_registered_association_limit`) in PRT and IND: the limit of BRA (1,202 m) is not transferred, the pilot classes `RELIABLE` and `PROBABLE` of the audit of 2026-12-16 are not associations of v2, no spatial proximity is converted into an association, no discharge of a large river stands for a small plant, hydro is never converted into MWh or added to the solar and wind energy losses. The expansion of the hydro evaluation to PRT and IND is on the roadmap of v3. (b) `config/official_scope.yaml` declares `hydro_applicability` per country and `core/official_scope.py` checks the matrix by country: solar and wind 15 members in every country; the three hydrological models (45 combinations) where the hydro fleet is `evaluable`; where it is `not_evaluable`, the explicit state in `fleet_risk_coverage` (every hydro plant in the class of the reason, none eligible), `fleet_risk_components` and the F7 hypothesis states, and no hydrological member in F7. An absence is never accepted as a state. (c) The calculations of the round of 2026-12-15 were produced under `prereg-v2-a2`; their conformity is re-evaluated under `prereg-v2-a3`, a post-round amendment of the conformity contract of the finalizer with the limitation L-276 and DEC-122 (`docs/prereg/prereg-v2-a3.md`). It changes no formula, datum, parameter, scenario, algorithm or hypothesis H1 to H5. (d) Phases are reused only if their fingerprints and artifacts are proven unchanged (DEC-155 exception of the owner, 2026-12-16).

Justificativa: the finalizer required three hydrological models in every country, contrary to D-M1-013 (DEC-122) and L-276; the round was complete in every phase and was refused only for that.

Referência: M-F7-13, M-M1-06, L-276, L-289; DEC-122, DEC-155, DEC-158, DEC-159; OQ-142 (closed with scope limitation); audit `_notas_geofrea/v2/oq142_hydro/`.

## [2026-12-16] DEC-161 - Closure of the open-question ledger and V3 backlog

Decisão: formal states `OPEN_PENDING_OWNER`, `CLOSED`, `CLOSED_WITH_SCOPE_LIMITATION` and `DEFERRED_TO_V3` enter the ledger vocabulary. OQ-098, OQ-100 and OQ-103 are CLOSED; OQ-097, 099, 101, 102, 106, 131 and 132 are CLOSED_WITH_SCOPE_LIMITATION (L-314 to L-316); OQ-013, 064 and 095 are DEFERRED_TO_V3 (L-317 for resolution). F8 publishes only from the preserved official round through `official_gate.py` and the transactional wrapper `scripts/audit/run_f8_official.py`. The V3 backlog (platform, resolution sensitivity, hydro, legacy cleanup, naming) is undated.

Justificativa: the owner approved each disposition in Session 9B; no record was deleted.

Reabertura: OQ-097, 099 and 102 when a technology or resource is added or a country lacks an aligned layer; OQ-101 when a schema change of another phase breaks a reader; OQ-106 when the owner decides to freeze ZZZ fingerprints; OQ-131 with a pre-registered aggregation method for S15 and S16; OQ-132 when plant cells are added to F4 or exact coordinates arrive; OQ-098 when the thesis class or preamble changes; OQ-100 when the country lists diverge; OQ-103 when the slope source changes; OQ-013, 064 and 095 when V3 starts (platform, resolution runs at 0.025 and 0.1 degrees, BRA-scale F1 timing).

Referência: OQ ledger in `docs/STATUS.md`; L-314 to L-317.

## [2026-12-16] DEC-162 - Exploratory question RQ-T, licence and citation metadata

Decisão: the cross-cutting question "climate versus territory" (RQ-T) is exploratory and post-analysis, not a confirmatory hypothesis, and does not touch the pre-registration (`docs/evidence/rqt_climate_vs_land_2026-12-16.md`); its METHODOLOGY entry is DEC-163. `LICENSE` (Apache-2.0, original code only), `THIRD_PARTY_NOTICES.md`, `CITATION.cff` and `docs/PUBLICATION.md` are added; unverified licences stay `[NV]`. No external publication, release or DOI.

Justificativa: owner instruction of Session 9B; the owner confirmed on 2026-12-16 that neither UFMG nor the funder holds further rights over the original GeoFREA code. Third-party components keep their own terms.

Referência: Session 9B; OQ-072.

## [2026-12-16] DEC-163 - RQ-T enters METHODOLOGY 12.3.0

Decisão: Section 1.1 receives RQ-T with the owner's exact wording, classified as an exploratory cross-cutting synthesis question identified as a post-analysis. It is not a hypothesis; `prereg-v2-a3`, its digest, parameters and scope are unchanged.

Justificativa: explicit authorization of the owner (Session 9B); the question was formulated after the official results and must stay distinct from the pre-registered ones.

Referência: DEC-162; `docs/evidence/rqt_climate_vs_land_2026-12-16.md`.

## [2026-12-16] DEC-164 - F8 gate accepts the official round 12.2.0 under METHODOLOGY 12.3.0

Decisão: the publication gate accepts one explicit exception: the preserved declaration of the official round 20261216T023657Z-699973b1 (pinned by SHA-256), methodology 12.2.0, published by a build of 12.3.0, with the tag `prereg-v2-a3` and its pinned aggregate digest, DEC-163 recorded, and a METHODOLOGY that differs from the text at the round commit only by RQ-T, its version row and its changelog row. Every other difference is refused; every other check is unchanged. The provenance records the exception.

Justificativa: owner decision of Session 9B (option A). RQ-T adds no hypothesis, variable, parameter, procedure, datum or result, so the round is not affected; the declaration, the tag and the artifacts are not modified.

Referência: DEC-154, DEC-163; `results_synthesis/official_gate.py`; `tests/unit/test_official_gate.py`.

## [2026-12-29] DEC-165 - Speed-up of F2a after the official round; amendment `prereg-v2-a4`

Descrição: the speed-up of F2a alters `code:grid_alignment`, a selector of the registered digest, which is a deviation (M-F7-13, DEC-156).

Decisão: the owner accepts the deviation and authorizes the amendment (2026-12-28 and 29). The annotated tag waits for a verdict on the publication gate (section 4 of the amendment).

Justificativa: same values in every compared file (0 different of 870), with a shorter run.

Referência: M-F7-13; DEC-156, DEC-164; `docs/prereg/prereg-v2-a4.md`.

## [2026-12-29] DEC-166 - The publication gate reads the registration tag in force at the round

Descrição: the gate read the highest amendment tag and required it to be an ancestor of the commit of the round, so an amendment made after the round (`prereg-v2-a4`, DEC-165) would block the publication of that round.

Decisão: the gate reads the highest `prereg-v2-a<N>` whose commit is an ancestor of the commit of the round. Authorized by the owner on 2026-12-29. `AUTHORIZED_EXCEPTION` (DEC-164) is unchanged.

Justificativa: the registration that a round can cite is the one that existed when it ran.

Referência: M-F7-13; DEC-154, DEC-164, DEC-165; `results_synthesis/official_gate.py`.

## [2027-01-01] DEC-167 - V3 opens: the public platform

Descrição: v2 is closed (declared 2026-12-21) and the platform of OQ-013 (DEFERRED_TO_V3, DEC-161) is opened as milestone V3-P.

Decisão: V3 is a static site that reads the frozen official round `20261216T023657Z-699973b1`; it changes neither the method, the pre-registration nor the outputs. Hosting, the licence of cell-level data and the time of publication stay with the owner (D1 to D8, gate G1; publication gate G2). OQ-013 leaves `DEFERRED_TO_V3` and is tracked by the plan. Authorized by the owner on 2027-01-01.

Justificativa: the results exist and are frozen; the plan separates display from science.

Referência: DEC-161; `docs/V3_PLAN.md`.

## [2027-01-01] DEC-168 - V3 early preview with synthetic data

Descrição: the owner asked to see the site online from the skeleton and the home page, at the GitHub Pages address of the repository.

Decisão: the plan gains V3-09P, an early preview built with the synthetic bundle only and a visible banner; no real value and no file derived from real data is published before G1 and G2. For this preview the owner authorized, on 2027-01-01, D3 (GitHub Pages of this repository) and D4 (English default, Brazilian Portuguese) as recommended; gate G1 stays open and D1, D2, D5, D6, D8 are not decided. D7 is changed only for the preview: the site may be online with synthetic data before G2; results stay local until G2. Push of main, enabling Pages and each deployment need the owner's separate authorization. The licence and decision reports of V3-03 stay outside the repository (derived from real data).

Justificativa: the owner reviews the design as it grows; the synthetic bundle discloses nothing of the thesis.

Referência: DEC-167; `docs/V3_PLAN.md`.

## [2027-01-01] DEC-169 - The preview lives in a separate repository

Descrição: pushing this repository would publish its local commits, among them the thesis-hub reading of results (`e28d58d`), while D7 keeps results local until G2.

Decisão: the early preview of DEC-168 is hosted in a separate public repository that holds only the site source, the synthetic bundle and a manual Pages workflow, exported by `web/scripts/export_preview.mjs`. The address is therefore that of the new repository (name to be confirmed, default `GeoFREA-platform`), not `https://dougzso.github.io/GeoFREA/`; D3 changes only for the preview. This repository is not pushed for the preview. Creating the repository, enabling Pages and each deployment need the owner's separate written authorization. Chosen by the owner on 2027-01-01.

Justificativa: the preview discloses nothing of the thesis and D7 stays intact; the cost is a second repository and a copy of the source.

Referência: DEC-167, DEC-168; `docs/V3_PLAN.md`.

## [2027-01-01] DEC-170 - Expansion of the name GeoFREA and name of the preview repository

Descrição: the acronym had no recorded meaning; the owner wants a name that says what the thesis does.

Decisão: GeoFREA is read as "Geospatial Fleet Risk, Expansion and Adaptation"; the brand, the package and the tags do not change. The platform carries the subtitle "Climate adaptation of power supply planning". "Low carbon transition" stays out of the name because GHG abatement is out of scope. The preview repository is `geofrea-platform` (public). Chosen by the owner on 2027-01-01.

Justificativa: the expansion matches the modules (fleet risk, supply gap, adaptive expansion) and keeps the history of the thesis.

Referência: DEC-169; `docs/V3_PLAN.md`.

## [2027-01-01] DEC-171 - The synthetic preview is online

Descrição: the owner authorized creating the public repository, the push, enabling Pages and the first deployment (DEC-169, DEC-170).

Decisão: `https://github.com/DougzSO/geofrea-platform` (public) was created with one commit, `257eff6`; GitHub Pages was enabled with build type `workflow`; the workflow `pages` ran by hand (run 53187407156, all steps green, including tests, link check and the preview check) and published `https://dougzso.github.io/geofrea-platform/`. The published pages (6 fetched, HTTP 200) passed `check_preview.mjs`: only HTML, CSS and XML, no marker of real data, banner present. This repository (`GeoFREA`) was not pushed. The preview shows synthetic data only; D1, D2, D5, D6, D8 and gate G1 stay open.

Justificativa: the owner reviews the design while the site grows, without disclosing results (D7).

Referência: DEC-168, DEC-169, DEC-170; `docs/V3_PLAN.md`.

## [2027-01-01] DEC-172 - Preview updated with the home map and the design

Descrição: second deployment of the synthetic preview, authorized by the owner on 2027-01-01.

Decisão: `DougzSO/geofrea-platform` commit `80e4d44` (home map on the synthetic bundle, full design) was pushed and deployed by hand (run 53188989822, all steps green). Pages fetched from the published site (en, pt-br, a country page, CSS and scripts) passed `check_preview.mjs`. `GeoFREA` commit `1ff5db6` holds the source. V3-09 stays TODO until the real bundle and G1.

Justificativa: the owner reviews the design online; nothing of the thesis is disclosed.

Referência: DEC-171; `docs/V3_PLAN.md`.

## [2027-01-01] DEC-173 - Gate G1: decisions D1 to D6 and D8

Descrição: the owner accepted, on 2027-01-01, the recommendations of the decision sheet of V3-03 ("Concordo com tudo").

Decisão: D1 the world metric is `delta_e_relative` of `supply_gap_members`, scenario F0, ensemble rows, colored by agreement on the sign with the 2/3 limit (U-09), value, member counts and coverage always shown. D2 option B: per cell only CF, Weibull, distances and ids; no exclusion columns (E1 to E6, dominant exclusion, eligible area), no elevation, no `pvcz_zone`; capacity only in bins; condition: if UNEP-WCMC or the University of Bristol answer negatively on the silhouette of the candidate cells (OQ-144), the bundle becomes option C (regional tables and PNG only). The licence of the part derived from OSM distances stays under OQ-143. D3 GitHub Pages; the preview stays in `geofrea-platform` (DEC-169) and the address of the final site is fixed at G2 (V3-20). D4 English default and Brazilian Portuguese. D5 Natural Earth, de facto lines, disputed lines dashed, with a disclaimer (admin 1 outlines under OQ-146). D6 no value outside the registered ranges. D8 a live national curve for parameter sets other than S00 is allowed, labeled "exploratory, not a result of the official round". D7 (when to publish) stays open until G2; real data stay out of Git, Releases, artifacts and logs until the owner authorizes publication. Stage B may start. Decided by the owner.

Justificativa: the evidence and the options are in the decision sheet of V3-03; the conditions keep the licence rule 6 of `docs/PUBLICATION.md`.

Referência: DEC-167 to DEC-172; `docs/V3_PLAN.md`.

## [2027-01-01] DEC-174 - Bundle contract and web boundaries (V3-04)

Descrição: stage B opens with the contract between the exporter and the site, and with the outlines of D5.

Decisão: the contract 1.0.0 is `docs/platform/BUNDLE_CONTRACT.md`, with Pydantic models in `src/geofrea_platform` and a generated JSON Schema. The package lives outside `src/geofrea` by the owner's verdict of 2027-01-01: inside it, its modules would count as `code:wiring` of the pre-registered digest of the tag prereg-v2 and change it (a deviation), and the outside list belongs to the digest generator. It fixes the class rule of two thirds, D2 option B (restricted cell fields refused), D6 (nominal value inside its range) and the limits of 25 MiB per file and 60 MiB per bundle. The owner ordered the download of Natural Earth admin 1 on 2027-01-01; `scripts/data/acquire_platform_boundaries.py` fetched the 50 m file and, because it holds no first-level unit of Portugal, the 10 m file of the same source (public domain), with URL, date and SHA-256 in `manifest_admin1_<resolution>.json` of `raw/natural_earth/_global/`. M2 regions match outlines only by exact code (HASC, else ISO 3166-2): BRA 24 of 24, PRT 18 of 18, IND 29 of 31; the two unmatched (Dadra and Nagar Haveli, Daman and Diu) are OQ-147. The table stays outside the repository. OQ-146 is resolved and leaves the open questions.

Justificativa: the contract fixes the format before either side is written; an exact code never relates two regions by accident.

Referência: DEC-173; `docs/V3_PLAN.md`; `docs/platform/BUNDLE_CONTRACT.md`.

## [2027-01-01] DEC-175 - Exporter of the tables and the world metric (V3-05), contract 1.1.0

Descrição: the light part of the real bundle is produced from the official round, and the site gets a logo and a fuller design.

Decisão: the contract rises to 1.1.0 (owner's approval of 2027-01-01): a table model (`country_tables_<ISO>.json`, four tabs, states and nulls kept as they are), `limitations.json`, and the technology on each parameter. `python -m geofrea_platform.export` accepts only the round named in `outputs/official_round.json` (the id is an argument; another id stops), checks the hashes of its official products and every table it reads against `DATASET_INDEX.json`, reads through `ArtifactReader` the tables that the manifest registers, recomputes no scientific quantity, and refuses an output folder inside the repository or `outputs/`. The single pipeline import of the package is the `ArtifactReader` of the core. The world metric takes `supply_gap_members` (F0, ensemble); its coverage is the included capacity over the total, and `solar_wind` sums the solar and wind rows of `supply_gap_coverage`; the worst case is `delta_e_worst_mwh_yr` over the reference energy. The parameters are the nominal value (S00) and the limits of the F6 scenario tables, with unit, source and tier from `config/parameters.json`; a difference stops the export, and a parameter with no scenario row (the Indian line cost) is not live. The bundle of the run is in `GEOFREA_DATA_DIR/platform/<round>-tables/` (8 files, outside Git, D7); the licence fields say that the terms wait for gate G2. The folder validates with `--partial` because the outlines and cell layers come with V3-06 and V3-07. The home page gets a logo (a globe of cells in the class palette) and a fuller design; the design changes no number.

Justificativa: the exporter reads only what the round froze and stops on any difference, so the site cannot show a value the round did not produce.

Referência: DEC-173, DEC-174; `docs/V3_PLAN.md`; `docs/platform/BUNDLE_CONTRACT.md`.

## [2027-01-01] DEC-176 - Order of stage B, licences declared released, OQ-143 to OQ-145 and OQ-147 closed

Descrição: the owner asked to finish the world map as soon as possible and to close the open questions it could depend on.

Decisão: (1) the outlines and the tables of the real bundle come before the cell layers (V3-07 in two steps: the world bundle, then the cell layers of V3-06 added to it); V3-09 then runs on the real bundle. (2) The owner declared on 2027-01-01 that every licence of the sources is to be considered released, because the use is academic only. This is the owner's declaration, not a legal reading by the assistant: the attribution of every source stays in the manifest and on the pages, and gate G2 still decides when anything is published (D7). It closes OQ-143 (distances derived from OSM are exported, with attribution) and OQ-144 (option B of D2 stands; option C is not needed). (3) OQ-147: the two Indian regions without an outline are shown as "no outline" and keep their table rows; nothing is merged or invented. (4) OQ-145: India keeps seven live cost controls; without a documented primary source for the range no control is invented (D6). The four entries leave `docs/OPEN_QUESTIONS.md`.

Justificativa: none of them blocked the world map, but three blocked the cell layers of the country page; the owner's declaration and the conservative defaults remove the blocks without assuming a value.

Referência: DEC-173 to DEC-175; `docs/V3_PLAN.md`.

## [2027-01-01] DEC-177 - Cell layers and supply bins of the platform (V3-06), real bundle (V3-07)

Descrição: the layers of the country maps and the capacity input of the supply curve, within D2 option B.

Decisão: (1) layers are sparse (candidate cells of the central land scenario) with an index file; the degradation zone is not exported, only the derived low and high bounds; the number of members replaces the per-cell flag. (2) Capacity enters only as bins per land scenario and member (`m0`, `median`), split adaptively (energy share 0.001, at most 10 levels, at least 2 cells per bin). (3) Per-member CF files are not exported now (size) and move to V3-12. (4) Contract 1.1.0 was amended in place (unpublished). (5) The real bundle (75 files, 29.6 MB) is written to `GEOFREA_DATA_DIR/platform/` only and stays private until G2.

Justificativa: measured on the real cells, the reduced form and the median identity agree at 1e-15 and the bins reproduce the F6 curve within 0.51% (limit 1%); 15 of 15 traced values match.

Referência: DEC-175, DEC-176; `docs/V3_PLAN.md`; `docs/platform/BUNDLE_CONTRACT.md`.

## [2027-01-01] DEC-178 - Country page shell and map engine (V3-10)

Descrição: one tab structure and one map component for every tab of the country page.

Decisão: (1) seven tabs with the state (tab, technology, SSP, model, land scenario, fleet scenario, live parameters) in the URL; an invalid value returns to the default and is reported on the page. (2) The cell map draws one pixel per cell from the sparse layers, scaled by the cosine of the central latitude, with zoom, pan, value under the cursor, scale bar, legend with unit and outline; the regional map has the same interface. (3) No base map image: outlines and cells only, so there is no dependency on a tile server or its licence. (4) The synthetic bundle gains invented layers for one block of the invented country XAA; the preview check allows the files of a synthetic bundle under `bundle/`. (5) Overview and Potential show data; Climate, Fleet and gap, Cost, Expansion and Data and limits show a designed "later" state until V3-11 to V3-16.

Justificativa: the completion criteria are tests of known cells at the expected pixel (corners included), of the restored URL and of the layout at 360 and 1440 px, which run without a browser.

Referência: `docs/V3_PLAN.md` V3-10; DEC-177.

## [2027-01-01] DEC-179 - Tabs Overview and Fleet and gap (V3-11), contract 1.2.0

Descrição: the first two tabs with results of the country page.

Decisão: (1) Contract 1.2.0, amended in place: table `supply_gap_members`, column `sum_regional_deficits_mwh_yr`, and `regions_<ISO>.json` with the outlines of the M2 regions (Natural Earth admin 1 matched by exact code only; a region without a match keeps its table row, is named on the page and is not drawn; nothing is merged or invented). (2) The regional class is the one of the M2 table, never recomputed in the browser; `solar_wind` has none and its regions are not coloured. (3) The sentences of Overview come from templates by class and state; a null is `--`, a real zero is zero, and a missing national deficit or coverage gets its own sentence. (4) Hydro in its own block: the indicator S per member where evaluable, the reason where not. (5) The synthetic bundle gains invented tables for two countries built so that the world map and the tables tell one story; the real bundle is checked by the same test where it exists locally.

Justificativa: the completion criterion is a test that compares every displayed number with its cell in the three countries and four scenarios.

Referência: `docs/V3_PLAN.md` V3-11; DEC-175, DEC-177, DEC-178.

## [2027-01-01] DEC-180 - Partial gate G2: first public release with real data

Descrição: the owner authorized publishing the platform with real data, on the question of scope.

Decisão: (1) D7 is confirmed and gate G2 is opened in part: the first release shows the world map, Overview and Fleet and gap of BRA, PRT and IND; the other tabs stay out of the public site until done. (2) Publication uses a Release of the bundle in this repository and the manual workflow `deploy` (environment `production` with required reviewer, hash check against `web/bundle.lock.json`); the preview repository stays synthetic. (3) Creating the Release, enabling Pages and running the workflow each need their own authorization. (4) The owner confirms the real map in a browser before V3-09 is marked done.

Justificativa: publication of real data cannot be recalled once cached; the plan binds G2 to the owner's confirmation.

Referência: `docs/V3_PLAN.md` V3-18, V3-19, G2; `docs/platform/RELEASE.md`; DEC-176.

## [2027-01-02] DEC-181 - First public release online; banner and footer text; GADM and OSM confirmed

Descrição: the platform site went online with the real bundle (Release `platform-bundle-20261216T023657Z-699973b1`, deploy run 53225470733) and the owner reviewed it.

Decisão: (1) The owner confirmed that academic use of GADM and OSM is permitted and covers the public site. (2) The preview wording of the banner and footer is replaced by a statement that the results come from the thesis and are not peer reviewed yet. (3) The owner approves the production deployment in chat and Claude approves the environment through the API (memory note); the Release and the workflow run still need the owner's phrase. (4) The map of the home page is to get tabs that switch the indicator drawn on the world map; the list of tabs is pending the owner's choice.

Justificativa: a public site must not carry the words of the private preview.

Referência: DEC-176, DEC-180; `docs/platform/RELEASE.md`.

## [2027-01-02] DEC-182 - Views of the home map, contract 1.3.0

Descrição: tabs above the world map switch what it paints (owner approval 2027-01-02).

Decisão: (1) Three views: Supply gap (class of agreement, as before), Worst member (`worst_case` on a diverging ramp scaled by the countries shown) and Fleet risk (class of `s_country` per technology). (2) New file `world_fleet.json` (contract 1.3.0): median, minimum, member count, shares and the class of rule U-09 over the member signs, from `fleet_risk_country`; a technology M1 does not evaluate keeps its reason and is gray, never zero. The class is computed once, in the exporter. (3) The banner of the real site is removed; the synthetic preview keeps its banner. (4) The bundle version string is unchanged; the lock file and the Release change, so a rollback runs the workflow from the commit of the earlier lock.

Justificativa: the bundle already held the numbers; only the derived rows were missing. Values traced to `country_tables` (7 of 7, no difference).

Referência: `docs/platform/BUNDLE_CONTRACT.md`; DEC-180, DEC-181; M-M1-02, M-F7-14 (U-09).

## [2027-01-02] DEC-183 - Home page: two more map views, six text cards, no country search

Descrição: owner review of the first public map (2027-01-02).

Decisão: (1) Two views from rows already in `world_metric.json`, with no contract change: Members with a loss (`share_negative`) and Capacity assessed (`coverage_share`), each painted on an absolute scale from none to all. (2) The country search and the heading above the map are removed; the text cards become six (tabs and method added). (3) The home script loads its model with the version of the script (`?v=` of the build), because a browser that kept an old model next to a new page left the tabs dead. Views that need new data (operating fleet size, technical potential, cost, adaptive expansion) wait for a contract change and the owner's verdict.

Justificativa: the numbers already shipped; only their painting changes.

Referência: DEC-182; `web/static/js/worldmap-model.mjs`.

## [2027-01-02] DEC-184 - Tabs Climate and Potential, contract 1.4.0

Descrição: plan V3-12 approved by the owner (2027-01-02).

Decisão: (1) The Climate tab shows the F4 `climate_maps` grid figure per variable (radiation, wind, temperature), converted to lossless WebP, with alt text built from the page strings; the interactive climate layer is deferred for size. The window 2071-2100 is labeled as sensitivity (OQ-118, DEC-106). (2) The Potential tab gains a land selector, a table by land scenario (area, GW, TWh/yr and capacity factor at the reference climate, range over the members) and a bar chart by land scenario with the reference climate marked; the texts state that the potential is gross and that the land scenarios are limits. (3) Contract 1.4.0 adds `climate_figures_<ISO>.json` and the WebP files; the validator refuses an image without an index entry.

Justificativa: the PNGs are 2244x2952 px and already in the round index; lossless conversion keeps the pixels and the bundle stays at 32.7 MB (limits 25 MiB per file, 60 MiB in all).

Referência: `docs/V3_PLAN.md` V3-12; DEC-106; `src/geofrea_platform/climate.py`.

## [2027-01-02] DEC-185 - Interactive climate map, contract 1.5.0, bundle limit 80 MiB

Descrição: owner review of the first Climate tab (2027-01-02), who chose option A.

Decisão: (1) The Climate tab shows an interactive map (same cell map as the Potential tab) of the ensemble-mean change of radiation, wind and temperature by emission scenario, window 2041-2070, with a second layer for the share of models that agree on the sign; the grid is the 0.05 degree grid of the F4 forcing, in percent (radiation, wind) or kelvin (temperature). The static figures stay below it for both windows. (2) Contract 1.5.0 adds `climate_layers_<ISO>.json`, its index and 18 layers per country. (3) The bundle limit of the validator rises from 60 MiB to 80 MiB because the layers add about 30 MB; the limit is a guard of the platform, not of the method.

Justificativa: the interactive layers make the tab consistent with the others; the agreement share uses the rule of the static figures (two thirds).

Referência: DEC-184; `src/geofrea_platform/climate_layers.py`.

## [2027-01-02] DEC-186 - LCOE kernel in the browser (V3-13)

Descrição: plan V3-13 approved by the owner (2027-01-02), with the three points as recommended.

Decisão: (1) The kernel is plain ES modules with JSDoc types (`web/static/js/lcoe-kernel.mjs`), not TypeScript, because the site has no build step. (2) It repeats the reduced form of `geofrea_platform.reduced` in double precision: annuity and energy annuity with the limit at zero rate, LCOE per cell with infinity for zero energy, supply curve from the bins, the presets S00, S15 and S16 from the registered ranges, and a checker that refuses a value outside the registered range, a parameter without a range, a lifetime that is not whole and non-finite inputs (D6). (3) The reference vectors in `web/tests/fixtures` now hold the presets and the curves from `build_scenarios` and the reduced form; `tests/unit/test_platform_reference_vectors.py` regenerates them with the Python kernel and compares, so a change of the kernel of F6 fails the unit job. (4) No worker: the largest country (BRA wind, 178,289 cells) takes 24 ms per evaluation in Node on the development machine, below the 50 ms limit; the Cost tab measures again in the browser.

Justificativa: largest relative difference to the kernel of F6 in the vectors is within 1e-9 and a test shows that an error in the degradation term is caught. The bundle does not carry the fixed parameters `opex_var_usd_per_mwh` and `reference_project_mw`; V3-14 must add them to `parameters.json` before the tab can show the central case.

Referência: DEC-185; `docs/V3_PLAN.md` V3-13, V3-14.

## [2027-01-02] DEC-187 - Tab Cost with adjustable parameters and fixed parameters in the bundle (V3-14)

Descrição: plan V3-14 presented and executed at the owner's request (2027-01-02).

Decisão: (1) Contract 1.6.0: `parameters.json` gains `fixed` (`opex_var_usd_per_mwh`, `reference_project_mw` by country and technology, read from the row S00 of the F6 scenarios and the configuration); the export stops if that row bills a road or a transmission loss. (2) The Cost tab recomputes the cost of every cell in the browser with the kernel of DEC-186 on each slider move; sliders are limited to the registered range (D6), an address value outside it is refused and reported, and the set is kept in the address as `p.<name>`. (3) The colour scale is fixed for the country and technology from the limit cases S15 and S16 (top at the 98th percentile of S16), the difference from the central case uses a symmetric scale. (4) The national curve is drawn from the supply bins of the chosen land scenario; for a set other than S00 it carries the D8 label and the central curve stays behind it. (5) The reading of the curve has no default cost and makes no judgement of viability. (6) No worker: the largest country evaluates in about 24 ms.

Justificativa: the kernel needs the fixed parameters and the bundle did not carry them; a fixed scale is the only way a change of a parameter is visible; the notes of L-054, D8 and the statement that only the cost changes are always on the page.

Referência: DEC-186; `docs/V3_PLAN.md` V3-14; `web/static/js/cost-model.mjs`.

