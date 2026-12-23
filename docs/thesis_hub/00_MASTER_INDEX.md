# Thesis hub: master index

DRAFT 2026-12-23. This folder is a reading layer over the documents of GeoFREA v2. It does not replace any of them. Where the hub and a source disagree, the source wins, and the hub is the one to fix.

| File | What it is |
|---|---|
| `00_MASTER_INDEX.md` | This index: where each thesis question is answered. |
| `01_METHODOLOGY_CONSOLIDATED.md` | The method in one reading path: questions, hypotheses, scope, pipeline, uncertainty. |
| `02_DATA_AND_PLATFORM_ARCHITECTURE.md` | Data banks, folder roles, endpoints and conventions for the v3 platform. |
| `03_RESULTS_SYNTHESIS_F1_F4.md` | What F1 to F4 produced, per country, with measured volumes. |

## Sources that stay authoritative (not copied here)

| Need | Source |
|---|---|
| The method (single source of truth) | `docs/METHODOLOGY.md` |
| Why a choice was made | `docs/DECISIONS.md` (append-only) |
| Operational state of phases and runs | `docs/STATUS.md` |
| Pre-registered hypotheses and rules | `docs/prereg/prereg-v2.md` |
| Declared limits, Tier 3 values | `docs/LIMITATIONS.md` |
| Open items | `docs/OPEN_QUESTIONS.md` |
| One contract per phase | `docs/phases/*.md` |
| Measurement reports cited by the text | `docs/evidence/` |
| Thesis LaTeX (intro, theory, methods, hypotheses) | `docs/thesis/` |
| Data layout, volumes, schemas | `GeoFREA_data/DATA_ARCHITECTURE.md` |
| Catalog of every data store | `database/CATALOG.md` |
| Index of every output file with SHA-256 | `GeoFREA_data/outputs/DATASET_INDEX.json` |
| Frameworks and repositories | `database/FRAMEWORKS_INVENTORY.md` |

## Question to answer map

| Question | Method | Phases | Results where |
|---|---|---|---|
| RQ1 comparable spatial potential | METHODOLOGY 5 (F3, F5) | F2a, F3, F5 | `outputs/<ISO3>/technical_potential`, F8 |
| RQ2 site-level cost with territory | METHODOLOGY 5 (F2b, F6) | F2b, F3, F6 | `outputs/<ISO3>/lcoe_modeling` |
| RQ3 multi-SSP effect on fleet, supply, potential | METHODOLOGY 5, 6 | F4, F5, F6, M1, M2 | `climate_forcing`, `fleet_risk`, `supply_gap` |
| RQ4 robustness rule (U-09) | METHODOLOGY 6 | M3, F7 | `adaptive_expansion`, `climate_evaluation` |
| RQ5 generalisation BRA, PRT, IND | METHODOLOGY 2 (S-01) | all | F8 comparison tables |
| RQ-T climate versus land (exploratory) | `docs/evidence/rqt_climate_vs_land_2026-12-16.md` | F5, F7 | outside `prereg-v2-a3` |
| H1 to H5 | `docs/prereg/prereg-v2.md` | M1, M2, M3, F7 | `docs/thesis/hypotheses/` |

## Reading order for a new reader

1. `docs/METHODOLOGY.md` sections 1 to 4 (anchor, scope, framework, pipeline).
2. `01_METHODOLOGY_CONSOLIDATED.md`.
3. `02_DATA_AND_PLATFORM_ARCHITECTURE.md`.
4. `03_RESULTS_SYNTHESIS_F1_F4.md`, then `docs/STATUS.md`.

## Maintenance

The hub is edited by hand when a source changes its structure, not when a value changes. Values live in the sources. No numbers of results are quoted here except measured file counts and sizes.
