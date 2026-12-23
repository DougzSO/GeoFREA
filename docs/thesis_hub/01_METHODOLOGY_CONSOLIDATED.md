# Methodology, consolidated

DRAFT 2026-12-23. A reading path through `docs/METHODOLOGY.md` (version 12.3.0 in `STATUS.md`). Rule identifiers (`M-`, `U-`, `A-`, `V-`, `S-`, `T-`) are those of the source; check them there before citing.

## 1. Question and claim

Climate change redistributes generation in space, not only removes it. RQ0 asks how much it redistributes the generation of the existing and planned fleet of a country, what supply gap follows, and where to add solar and wind at lowest cost and risk. RQ1 to RQ5 and the exploratory RQ-T are in METHODOLOGY 1.1. Objectives RO1 to RO5 are in 1.2; the five hypotheses H1 to H5 in 1.3 (pre-registered in `prereg-v2`, tag `prereg-v2`; official round under tag `prereg-v2-a3`). H1 is exploratory in v2.

## 2. Scope (METHODOLOGY 2)

- Countries: Brazil, Portugal, India (S-01). Code serves any country with data.
- Fleet: hydro, solar, wind. Expansion: ground-mounted utility PV and onshore wind (S-02). Thermal is v2.1.
- Futures: SSP1-2.6, SSP3-7.0, SSP5-8.5; five ISIMIP3b models (GFDL-ESM4, IPSL-CM6A-LR, MPI-ESM1-2-HR, MRI-ESM2-0, UKESM1-0-LL); core window 2041-2070 against 1995-2014; 2071-2100 only in climate maps (S-03 to S-05).
- Decision unit: 0.05 degree cell, 5 x 5 pixels of the 0.01 degree grid (S-06); 0.1 degree is a sensitivity (V-07).
- Currency: constant 2024 USD (S-07). Excluded: GHG abatement, biomass, thermal, seismic, transport decarbonisation, sea-level rise, wildfire (S-08).

## 3. Conceptual chain

Geographic potential (eligible area) to technical potential (capacity, CF, energy) to economic potential (site LCOE), then three modules on the fleet: M1 fleet risk, M2 supply gap, M3 adaptive expansion. Territory enters by hard exclusions and monetised cost drivers only; no weighted overlay (METHODOLOGY 3).

## 4. Pipeline (METHODOLOGY 4)

| Block | Phases | Product type |
|---|---|---|
| Data | F1, F1b | layer registry, audit report (findings never block) |
| Space | F2a, F2b, F3 | aligned rasters, siting layers, candidate-cell table |
| Climate | external_inputs, F4, climate_maps | change factors per member, runoff change |
| Potential and cost | F5, F6 | capacity, CF, energy, LCOE per cell and member |
| Fleet and system | M1, M2, M3 | fleet change, national gap, expansion portfolios |
| Validation and synthesis | F7b, F7, F8 | plausibility checks, member synthesis, thesis outputs |

Three transitions matter: end of F3 turns rasters into tables; F4 creates the climate-member axis `m` (15 members plus reference `m0`); F7 only summarises persisted tables and recomputes nothing. A phase invalidates a consumer only when the content hash of an artifact it requires changes (A-02).

## 5. Uncertainty

Climate uncertainty is carried by member agreement; cost uncertainty is reported as ranges (deterministic scenarios S00 to S16 in F6, no draws). Robustness rule: U-09 (METHODOLOGY 6). Statistical limits of each hypothesis are stated in `docs/thesis/hypotheses/`.

## 6. Reproducibility controls

- Code and configuration fingerprints per phase; a changed fingerprint invalidates caches. `--plan` shows what a change affects.
- SHA-256 verification of inputs before writing (M-F4-08); manifests per run.
- Frozen references under `outputs/references/<sha256>/` must not be touched.
- Regression: V-01 fixtures on the synthetic country ZZZ, in the repository.
- Local suite at the Dec 2026 cleanup: 3262 passed, 1 skipped, 4 deselected.

## 7. Where the method is still open

`docs/OPEN_QUESTIONS.md` (unresolved only) and `docs/LIMITATIONS.md`. Null parameters of F5 to F8 are a pending item of the cleanup report.
