# CLAUDE.md: GeoFREA

## Project

GeoFREA is a spatially explicit framework for the climate adaptation of power supply planning (fleet risk, supply gap and adaptive solar and wind expansion), built for Douglas's PhD thesis (UFMG). This is v2; v1 is summarised in `docs/v1/record.md` and lives in the tags `v1.0`, `v1.1` and `v1-final`. Its scientific method, scope, phase contracts, and thesis outputs are defined in `docs/METHODOLOGY.md`, which is the single source of truth. Anything in code or in other documents that conflicts with `docs/METHODOLOGY.md` is a defect or an open question, never an alternative authority.

V3 is the public platform (a static site, `web/`, and the export package `src/geofrea_platform`, kept outside `src/geofrea` so that the pre-registered digest does not change); its plan and command checklist are in `docs/V3_PLAN.md`. It only reads the frozen official round of v2 and never changes the method, the pre-registration or the outputs; the scope reminders below bind the science (phases F1 to M3), not the platform code.

All documentation, code, comments, docstrings, and commit messages are in US English.

## Session start

Read, in this order, before proposing or doing anything:

1. `docs/STATUS.md` (the only manual source of operational state) and `docs/README.md` (index)
2. The sections of `docs/METHODOLOGY.md` referenced by the task (at least the phase specification and the related A-, U-, V- items)
3. `docs/phases/<phase>.md` for the phase being touched
4. `docs/OPEN_QUESTIONS.md` entries that block the phase

Then run `python scripts/maintenance/doc_sync.py session-start` (the `SessionStart` hook does it) and review any pending sync report before new implementation.

The documents describe the current state only; the history is in git and in the tags. Reports that the documents cite are in `docs/evidence/`.

## Authority and change rules

- `docs/METHODOLOGY.md` is edited only with explicit authorization from Douglas, following its Section 0 change protocol.
- If implementation requires deviating from, reinterpreting, or extending a methodology item, open an entry in `docs/OPEN_QUESTIONS.md`, stop work on that item, and report. Never implement a deviation first.
- A methodological value without a documented primary source is never assumed. Register it as an open question awaiting Douglas's verdict.
- If a value depends on data that does not exist yet, register the approved protocol, not a value. The value enters only after the data exists.
- When delegating to a subagent, pass the command verbatim. A subagent or the main session must not replace, narrow, or defer an instructed action; if an action seems wrong or too large, stop before executing and report the objection for Douglas's verdict.

## Record keeping

Where things are recorded:

| Record | Content | Mode |
|---|---|---|
| `docs/METHODOLOGY.md` | Method, architecture, outputs | Static, versioned |
| `docs/phases/<phase>.md` | Phase contract, conformance table, active implementation decisions | Current state, rewritten in place |
| `docs/DECISIONS.md` | Decisions of v2, from DEC-001 | Append-only |
| `docs/OPEN_QUESTIONS.md` | Unresolved items only | Items leave when resolved |
| `docs/LIMITATIONS.md` | Declared limitations and every Tier 3 value | Append and maintain |
| `docs/STATUS.md` | Operational state: milestones, phases, country runs, COMMAND 308 matrix | Rewritten in place |
| `docs/DOC_SYNC_POLICY.md`, `docs/DOC_SYNC_MAP.json` | Documentation sync cycle and impact map | Maintained |
| `docs/CONVENTIONS.md` | Coding conventions | Maintained |

What triggers a record in `docs/phases/<phase>.md`:

- A change to a scientific result, a data contract, or the interpretation of a methodology item: record it as an implementation decision (`D-<phase>-nnn`), at most about eight lines.
- A bug fix that changes results: one line under the decision it affects, or a new decision if none applies.
- Refactoring or performance work without result changes: commit message only.
- A superseded decision leaves the active section; the history is in git.

Code, docstrings, phase contracts, documents and thesis text describe the current state only; the reason for a change goes in `docs/DECISIONS.md` and the commit message.

When an open question is resolved: move the resolution into the relevant phase record (decision or conformance row), update `docs/METHODOLOGY.md` only if the resolution changes a methodology item and Douglas authorized it, then delete the entry from `docs/OPEN_QUESTIONS.md`.

## Session end

At the end of every session that changed code or documents:

1. Update the conformance table and decisions of the touched phase record.
2. Update `docs/STATUS.md` (last-updated date, phase status, country status, summaries of at most 200 characters).
3. Add any new Tier 3 value or limitation to `docs/LIMITATIONS.md`.
4. Close the documentation sync cycle (next section). A normal end of task with the sync pending is forbidden; the `Stop` hook blocks it.
5. The project continuity index in the assistant memory (outside the repository) holds only paths of the official sources, the document hierarchy, permanent resume rules, startup instructions and lasting architecture references. Update it only when one of those changed (the `finalize` reminder flags the likely cases); never copy state, commits, CI or pending items into it, and do not sync it on every task.

## Documentation sync

Tooling: `scripts/maintenance/doc_sync.py`, map `docs/DOC_SYNC_MAP.json`, policy `docs/DOC_SYNC_POLICY.md`, hooks in `.claude/settings.local.json` (`SessionStart`, `Stop`; wrapper `scripts/maintenance/doc_sync_hook.ps1`). Run it without being asked:

- During a task, after each logical batch: `doc_sync.py impact`; analyze the documents the map lists; update only those whose authority or content really changed; record what depends on evidence or on Douglas in `docs/STATUS.md` or `docs/OPEN_QUESTIONS.md`.
- Listing the impacts does not end the cycle. For each candidate document: evaluate individually whether it was really affected; update those whose authority or content changed; record `NO_UPDATE_REQUIRED` with a justification when no edit is needed; keep scientific and methodological decisions under Douglas's approval; check the coherence between sources before `finalize`. No indiscriminate cascade and no duplicated content.
- Before ending: `doc_sync.py report`; check STATUS, methodology (only with authorization), OQs, limitations and phase records; `review` each change (`UPDATED`, `NO_UPDATE_REQUIRED`, `OWNER_DECISION_REQUIRED`, `EVIDENCE_PENDING`, with a justification); `validate`; the relevant documentation tests; `finalize`.
- The hooks watch the repository only. Evidence from an external run (such as COMMAND 308) enters through `doc_sync.py ingest-external` with explicit file paths.
- Never infer an approval of Douglas to close a pending item.

## Commits

- Pre-registration: the decision phases (F7, M1, M2, M3) run on real data only after the annotated tag `prereg-v2` exists, and the digest of the pre-registered subset must match the live configuration (METHODOLOGY M-F7-13). From the creation of the tag, a change to a selector of the digest is a deviation that needs Douglas's verdict.
- A phase F1 to F3 must not become stale because of a change in a document or in code that does not change its result: prove it with `python main.py <ISO> --phases <phase> --plan` before the commit.

- Never commit or push without explicit authorization from Douglas for that specific commit, after presenting the diff.
- Review and approval of a change and the commit itself happen in separate steps.
- `docs/thesis/cap1_introduction.tex` is a tracked file like any other (committed in `90f2629` by the author's express authorization); no file of `docs/thesis` is excluded from commits by rule: the usual rule applies, an explicit authorization for each commit.
- Temporary CI infrastructure or debug scripts (even gated to `workflow_dispatch` and planned for removal) need approval before each commit or push, and their creation and removal (with commit SHAs) are recorded in the related phase record.
- CI is verified per SHA in GitHub Actions and is never recorded in `docs/STATUS.md` by a follow-up commit (a record commit is itself a new HEAD with its own CI, so the record would never end). Procedure: (1) before the commit, run the local tests, checks and `doc_sync.py`; (2) before the push, read the base branch with `gh run list --branch main --limit 6` and report the conclusion of each workflow for the current HEAD and the last green commit of each; a red workflow is never carried silently: say which commit turned it red; (3) commit and push; (4) wait for every workflow of the new SHA and read the result directly from GitHub Actions (`gh run list`, `gh run view`); (5) if all pass, the validation is complete: report the SHA, each workflow's conclusion and the run link in the final report, without editing `docs/STATUS.md` and without another commit; (6) if one fails, investigate and fix the cause in a new commit, which gets its own normal CI run. A green result of one commit is never stated for another. The table of the `CI verification` section of `docs/STATUS.md` is a frozen historical record: no new row per SHA.
- Before a commit that changes code under `src`, run locally what the local suite does not cover: the synthetic end-to-end test (`tests/synthetic/test_zzz_end_to_end.py::test_every_phase_from_f1_to_f6_runs_and_succeeds`, as in the `synthetic-fixture` workflow) and the hand validator of the two cases (`scripts/synthetic/validate_zzz_by_hand.py <dir> <wind|solar> zzz`, as in the `hand-validation` job), and report the result with the diff.

## Read-only locations

- `GEOFREA_SHARED_RAW_DIR`: shared raw data (environment variable, never under repository root). Read-only. Never modified by the pipeline.
- `GEOFREA_LEGACY_BASELINE_DIR`: frozen legacy baseline outputs. Read-only reference for regression tests.
- `GEOWORLD_BASELINE_DIR`: legacy geoworld framework. Read-only. Used only to consult logic (never ported line by line) when a task explicitly requires it.
- `CRAEI_BASELINE_DIR`: CRAEI climate-risk framework. Read-only. Primary reference repository for climate data acquisition, hazard processing, and risk logic. Code may be copied into GeoFREA and adapted under METHODOLOGY A-11, with a provenance header. Never import from it and never edit it.

Note: All pipeline data lives in GEOFREA_DATA_DIR (external directory). No data is stored under the repository root (`outputs/`, `outputs_baseline_fc7b43d/`, logs, etc.).

## Regression and testing

- Frozen regression (METHODOLOGY V-01): integer, categorical and binary layers require exact parity; float rasters `|Δ| <= 1e-6 * |ref| + 1e-9` (`core/equivalence.py`) unless a documented platform difference justifies a larger bound in the phase record.
- Fixtures are refrozen only with Douglas's authorization, recorded in the phase record with the reason.
- Phases F3 onward are tested by analytical cases, invariants, and sanity ranges (V-02 to V-04), not by legacy parity.
- Every new method item needs at least one test that fails if the item is violated.
- The suite runs in parallel: `pytest -n 4 --dist loadfile` (pytest-xdist, in the dev extras) took 12 min on 2026-12-27 against 38 min in one process (3,266 passed, 1 skipped), with at least 3.8 GB of 14 GB free; close games and the browser first, and use `-n 2` on a machine with less memory. While editing, run the affected tests; before a commit, `pytest -m "not slow" -n 4 --dist loadfile`; before a merge, the full suite. The unit job of the CI uses `-n 4 --dist worksteal`. The memory caps of `core/memory_cap.py` bind the runs of `main.py` only: `tests/conftest.py` sets `GEOFREA_MEMORY_CAPS=0`.

## Concurrency

Before writing shared documents (`docs/METHODOLOGY.md`, `docs/phases/`, `docs/STATUS.md`, `docs/OPEN_QUESTIONS.md`, `docs/LIMITATIONS.md`), check for `.session-lock` at the repository root. If present, treat it as a concurrent session and do not write without coordination.

## Delegation policy

- Audit, inventory, provenance, and conformance work is executed in the main session. It is never delegated to a subagent.
- A subagent may only be used for a task whose completion criterion is a count or a file list, and only when the main session re-verifies that count or list afterward.
- Reporting an action as done when it was narrowed or skipped is a stop-and-report condition, not a deferral. Report it to Douglas immediately instead of continuing.

## Geometry over bounding box

Any tile, extent, or coverage claim about a country is decided by intersection with the GADM country polygon, never by bounding box. A bounding box overstates coverage in every non-rectangular country. Precedent: the BRA S36W057 tile and the IND 28-tile case were both wrongly included/counted under bounding-box logic and corrected only after GADM polygon intersection was applied.

## Memory safety

`groupby(...).transform(lambda s: s.rolling(...))` or `.groupby(...).apply(...)` over a full, ungrouped-in-advance table materializes a Series per group and concatenates them — with many thousands of groups this can exhaust machine RAM and crash the desktop (observed in a sibling framework, COMANDO 15/17; not yet hit in GeoFREA, checked 2026-09-29). Same risk for `.load()` before `.to_netcdf()`/`.to_dataframe()` on a dataset larger than a single already-cropped country-year (the real MemoryError fixed in F4-7, `fetchers/era5.py`'s `merge_yearly_files()`/`crop_to_country_polygon()`). Any new large-table or multi-year raster reduction must process per (country, model) chunk with an explicit, bounded memory footprint, not a single groupby/load over the whole table.

## Scope reminders

In scope (v2.0): BRA, PRT, IND; hydro, solar and wind fleet; solar PV and onshore wind expansion; five ISIMIP3b models; SSP1-2.6, SSP3-7.0, SSP5-8.5; window 2041-2070 (reference 1995-2014). Out of scope: GHG abatement, biomass, thermal plants (v2.1), seismic, transport decarbonisation, sea-level rise, wildfire. The window 2071-2100 is in scope only for the `climate_maps` at 0.05 degrees (OQ-118, DEC-106); it is out of scope for every other phase. Do not add code for out-of-scope items.
