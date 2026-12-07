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
