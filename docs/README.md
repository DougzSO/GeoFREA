# docs

Index of the documents of GeoFREA v2. The documents describe the current state only; the history is in git and in the tags `v1.0`, `v1.1` and `v1-final`.

| Document | What it is |
|---|---|
| `METHODOLOGY.md` | The method and the architecture, version 3.3.0: the single source of truth. Rules `M-`, `U-`, `A-`, `V-`, `S-`, thesis outputs `T-`. |
| `DECISIONS.md` | Decisions of v2, append-only, from DEC-001 ("GeoFREA v2 adopted"). |
| `OPEN_QUESTIONS.md` | Unresolved items only. |
| `PUBLICATION.md` | Publication products and figure attribution policy; `LICENSE`, `THIRD_PARTY_NOTICES.md` and `CITATION.cff` are at the repository root. |
| `LIMITATIONS.md` | Declared limitations and every Tier 3 value, one line each. |
| `CONVENTIONS.md` | How code, records and tests are written; the status vocabulary of `STATUS.md`. |
| `PIPELINE_GUIDE.md` | How the pipeline runs: the graph, when a phase resumes, what each phase costs, the commands. |
| `STATUS.md` | The central panel: the only manual source of operational state (milestones, phases, country runs, COMMAND 308 matrix). Start here. |
| `DOC_SYNC_POLICY.md` | How documentation is kept synchronized with the repository (cycle, hooks, external evidence). |
| `CONFIG_SCOPE_MATRIX.md` | Generated: configuration key, the phases that read it, their artifacts, the phases that become stale downstream (`scripts/maintenance/render_config_scope_matrix.py`). |
| `DOC_SYNC_MAP.json` | Routing rules of the sync tool: changed file pattern to the documents to evaluate. |
| `phases/` | One record per phase (`F1` to `F8`, `core`): the contract, the conformance table and the active implementation decisions `D-`. The records of F4 and F7 start empty, M1, M2 and M3 have their own records (`M1_fleet_risk`, `M2_supply_gap`, `M3_adaptive_expansion`). |
| `data/` | Provenance of data: grid and coverage. |
| `figures/` | Style guide, the single specification of the figures and examples. |
| `prereg/prereg-v2.md` | Text of the pre-registration `prereg-v2` (approved; registered in the tag `prereg-v2`). |
| `prereg/prereg-v2-a1.md` to `prereg-v2-a4.md` | Amendments of the pre-registration; `a4` (post-round, DEC-165, DEC-166) is the tag in force after 2026-12-29. |
| `V3_PLAN.md` | Plan of V3, the public platform: design, decisions D1 to D8 for the owner, and the commands V3-01 to V3-20 with the checklist that records which is done. |
| `V3_BACKLOG.md` | Undated items left out of V2 (DEC-161 and the cleanup lists). |
| `thesis_hub/` | Draft consolidation for the thesis text (index, methodology, data and platform, results F1 to F4); not a source of authority. |
| `evidence/` | Measurement and audit reports that the documents cite, by subject: `costs/`, `land_and_potential/`, `climate/`, `infrastructure/`, `v1_diagnostics/`. |
| `thesis/` | LaTeX text of the thesis (see its README). |
| `v1/` | `record.md`: the results and the diagnosis of v1; `inheritance.md`: one row per item of the v1 registers that carries over. |

Identifier prefixes: `M-<phase>-nn` method item, `D-<phase>-nnn` implementation decision, `DEC-nnn` decision, `OQ-nnn` open question, `L-nnn` limitation, `T-<id>` thesis output, `H<n>` hypothesis. A v1 decision cited in v2 text is written "v1 DEC-nnn".
