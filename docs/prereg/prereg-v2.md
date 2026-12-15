# GeoFREA pre-registration `prereg-v2`

| Field | Value |
|---|---|
| Status | Text and candidate digest approved by the owner on 2026-12-14 (DEC-155). Registered in the annotated tag `prereg-v2` on commit `53e72fc38e33b26b23fc5fb05ba26454d0874cd5` (DEC-156). |
| Methodology | `docs/METHODOLOGY.md` 12.1.0, which prevails over this text |
| Pre-registered subset | version 7 (M-F7-13) |
| Date | 2026-12-14 |

The rules below are fixed before any real run of F7, M1, M2 or M3. All modules they describe have been tested with synthetic data only; no real result of them exists and none is promised here.

## 1. Scope and countries

- Countries: Brazil (BRA), Portugal (PRT), India (IND). They are test cases; no conclusion is generalised beyond them.
- Fleet: hydro, solar and wind. Expansion: utility-scale ground-mounted solar PV and onshore wind.
- Climate: SSP1-2.6, SSP3-7.0, SSP5-8.5; window 2041-2070; reference 1995-2014. The window 2071-2100 enters `climate_maps` only and no hypothesis.
- Decision unit: 0.05 degree cell (5 x 5 pixels of the 0.01 degree grid). Currency: constant 2024 USD.
- Out of scope: GHG abatement, biomass, thermal plants (v2.1), seismic hazard, transport decarbonisation, sea-level rise, wildfire.

Questions and hypotheses are those of METHODOLOGY sections 1.1 to 1.3 (RQ0 to RQ5, RO1 to RO5, H1 to H5).

## 2. Data and provenance

| Group | Source |
|---|---|
| Borders and regions | GADM 4.1, levels 0 and 1 |
| Protected areas | WDPA (Protected Planet API v4) |
| Lakes, rivers, basins | HydroSHEDS (HydroRIVERS, HydroBASINS) |
| Land cover | ESA WorldCover 2020, 10 m |
| Elevation and slope | Copernicus GLO-30; FABDEM V1-2 for slope |
| Population and settlements | population layer of the registry; GHS-SMOD R2023A |
| Networks | transmission grid and substations; roads (GRIP4, OSM classes) |
| Resources | Global Solar Atlas PVOUT; Global Wind Atlas Weibull A, k and air density at 100, 150 and 200 m |
| Climate | ISIMIP3b bias-adjusted `rsds`, `tas`, `sfcWind`, `tasmax`, `pr`; discharge of h08, miroc-integ-land and watergap2-2e; ERA5 gust |
| Plants | Global Energy Monitor trackers (snapshot of September 2026) |
| Official demand plans (context only) | EPE PDE 2036 (BRA), DGEG RMSA-E 2025 (PRT), CEA 20th EPS (IND) |

Provenance is frozen in three places, all inside the digest: the input manifests of `config/raw_inputs/` (one per country, plus shared inputs and provenance documents), the climate acquisition manifests and hazard registry, and the per-country ERA5 gust hash. Limits: the manifests prove that a file is the listed one, not that its content is correct or covers the country (L-303); 53 files (72 country rows) had no earlier recorded hash (L-302); licence pages were not located for several sources (L-304); the legacy CMIP6 global files are checked for presence only (L-305); hashes of the provenance documents are not compared recurrently (L-306).

## 3. Parameters and scenarios

Numerical values live in configuration files that the digest pins; this document does not duplicate them.

| Subject | File |
|---|---|
| Technical and cost parameters, ranges, tiers | `config/parameters.json` |
| Land-availability scenarios, climate settings | `config/experiments.yaml` |
| H1 and H2 parameters, association limits | `config/fleet_risk.yaml` |
| Fleet scenarios and demand | `config/supply_gap.yaml` |
| Selection rules, pooling, cost scenarios | `config/adaptive_expansion.yaml` |
| F7 metric catalogue | `config/climate_evaluation.yaml` |
| Nature of H1 to H5; official scope | `config/hypotheses.yaml`; `config/official_scope.yaml` |

- Land scenarios: `central`, `restrictive`, `permissive`. F4 onwards uses `central`; the potential outputs report all three.
- Cost scenarios of F6: deterministic `S00` to `S16`, nothing drawn; M3 uses `S00`, `S15` and `S16`.
- Fleet scenarios: `F0` operating, then nested additions of construction, pre-construction and announced units up to `F3`.
- Tier 3 values are listed in `docs/LIMITATIONS.md`.

## 4. Method as implemented

- **F1 to F3.** Acquisition with provenance, audit, alignment to the 0.01 degree grid, exclusion shares E1 to E6, pixel eligibility as the product of the complements, minimum eligible cluster area, aggregation to 0.05 degree cells.
- **F4.** Change factors on the native ISIMIP3b grid: `delta_rsds = mean_window / mean_ref`; `delta_wind` as the same ratio of 3 x 3 neighbourhood means; `dT` additive; bilinear interpolation to cell centres and plant points. Hydrology forcing gives the relative change of discharge. Hazard indicators are context.
- **F5.** `P = eligible_area x LUF x PD`. Solar `CF_m = CF0 delta_rsds (1 + gamma dT)`, `CF0 = PVOUT / 24`. Wind: Weibull A at hub height by power-law interpolation between data heights, reference turbine IEA 3.4-130 in every cell and member. `E = P x CF x 8760`.
- **F6.** LCOE per cell and member at the central vector, with grid connection cost and degradation, and the deterministic cost scenarios.
- **M1.** A dimensionless sensitivity `S` per plant and member, no generation in MWh. Solar `delta_rsds (1 + gamma dT) - 1`; wind `CF_member / CF_m0 - 1` from the F5 kernel at the plant pixel; hydro the proportional relative change of discharge, with no response function. Population: operating units with exact coordinates; hydro also needs a `reliable` river association (limit registered per country; PRT and IND are exploratory). Region: GADM level 1. Three separate components, never summed across technologies.
- **M2.** `E_ref = P CF_m0 8760` and `dE = E_ref S` for solar and wind; national net, gross loss, gross gain and regional deficits per member and fleet scenario; demand `supply_only_counterfactual`. Hydro stays out of the main gap.
- **M3.** Fractional-knapsack fill by ascending LCOE: **B0** (least cost, all candidate atoms) and **I** (atoms of `favourable` regions only). Pooling **P0** (each region covers its own deficit; main result) and **P1** (national, labelled `copper_plate_pooling_hypothesis`). No other decision rule and no solver.
- **F7.** Synthesis of the persisted tables of F5, M1, M2 and M3 by climate member; recomputes nothing.

## 5. Hypotheses

No hypothesis has a p-value or a confirmatory test.

| Id | Nature | What is reported or decided |
|---|---|---|
| H1 heterogeneous effect | exploratory, descriptive | Criteria met when one eligible region has a robust negative and another a robust positive `S_region` and the cancellation index is at least 0.20 in 2/3 of the combinations. Eligible region: at least 5 plants and 5% of the reliable capacity; at least two eligible regions, else `not_evaluable`. |
| H2 loss hotspots | approved descriptive rule | `ts >= 0.60` and `ts - tc >= 0.20` in at least 2/3 of the combinations (definition below). |
| H3 adaptive compensation | descriptive | `C_m` and `rho`, continuously; `C_m >= 1` describes one row and is not a verdict. |
| H4 cost of adaptation | descriptive | H4-B (cost of covering the same future gap with future against reference potential and LCOE) is primary, decomposed into potential, cost and interaction terms; H4-A is context. |
| H5 context | descriptive | Technological and climatic channels of M-M3-05, with no ranking of dominance. |

**H2, definition** (M-F7-14, D-M1-005, D-M1-014), per technology and country, never across technologies:

1. Population: the eligible plants of the component (M-M1-09) with a robust negative sign, that is `S_i < 0` in at least 2/3 of the combinations in which `S_i` is defined. `N` is their number. With `N < 20` the result is `not_evaluable`.
2. In each combination: `L_i = P_i max(0, -S_i)`; the `ceil(0.20 N)` plants with the largest `L_i` are the top set (`N` counts the plants of the population with a defined `L_i` in that combination; ties keep the table order).
3. `ts` is the `L_i` of the top set over the `L_i` of the population; `tc` is the capacity `P_i` of the same top set over the capacity of the population.
4. A combination holds when `ts >= 0.60` and `ts - tc >= 0.20`. H2 is `supported` when it holds in at least 2/3 of the combinations that have positive exposure, else `not_supported`; with no such combination it is `not_evaluable`.

Combinations are (GCM, SSP) for solar and wind (15) and (GCM, hydrological model, SSP) for hydro (45); `m0` is not one of them.

H1 sensitivity: `min_region_plants` {3, 5}, capacity share {0.05, 0.10}, cancellation {0.10, 0.20}. H2: top fraction {0.10, 0.20}, `min_plants` {10, 20}, top share {0.50, 0.60}, excess {0.10, 0.20}. A result that changes among the alternatives is `threshold_sensitive`. The H1 criteria are met under noise with no regional organisation in most synthetic replicates (L-274), which is why H1 is descriptive.

## 6. Member matrix

- Climate members: 5 GCMs (gfdl-esm4, ipsl-cm6a-lr, mpi-esm1-2-hr, mri-esm2-0, ukesm1-0-ll) x 3 SSPs = **15**, plus the reference `m0`, listed and never in ensemble statistics.
- Hydrological members: 3 models x 5 GCMs x 3 SSPs = **45**.
- The matrix is closed: a missing table, member or row, or a non-unique key, stops F7 with nothing written.
- A sign is robust when at least 2/3 of the members agree (U-09). The members are an ensemble of opportunity: no probability and no interval.

## 7. Comparability

- Costs are summarised only among members solved for the same coverage target (relative tolerance 1e-9); otherwise the ensemble row is `not_comparable`, with null statistics and null sign counts.
- `rho` compares I and B0 at the same covered energy; B0 is recomputed when I covers less, and the extra uncovered energy is reported apart. `rho < 1` raises `comparability_audit_required` and that member leaves the statistics. With zero covered energy `rho` is `not_applicable`. The F7 summary of `rho` is the largest observed restriction premium among comparable members, not a worst climate case.
- H4: a reference that cannot cover the gap is `not_comparable` or `uncoverable`; no future-to-reference ratio is formed when the reference gap is zero.
- Energy losses of solar and wind are never summed or compared with hydro capacity indicators.

## 8. Metrics, units and states

The closed catalogue of `config/climate_evaluation.yaml` defines, per metric, source table and field, unit, denominator, valid states and the direction of the worst value with its reason. Units: GW, TWh/yr, MWh/yr, MW, MW-equivalent, ratio, `%`, USD2024/yr (LCOE-weighted, a comparative metric and not an annualised financial cost), USD2024/MWh. A value that is not available is null with its state, never zero. F7 reports counts by state, median, minimum, maximum, range, signs and, where a direction is justified, the worst valid value and its member. F7 makes no national cost total; OQ-131 (national totals under cost scenarios, F6 and F8) stays open and no F7 result depends on it.

## 9. Scientific environment

The official environment is the project `.venv`: Windows amd64, Python 3.11.9, recorded in `requirements.lock` with SHA-256 hashes, with GDAL 3.10.3 (rasterio) and 3.12.4 (pyogrio), GEOS 3.13.1, PROJ 9.5.1, NetCDF 4.9.3 and HDF5 1.14.6. Rebuild: `python -m pip install --require-hashes -r requirements.lock`, then `python -m pip install --no-deps -e .`. The reconstruction was demonstrated on the same machine. The CI runs on Ubuntu with other versions (geopandas 1.1.2 against 1.1.4); no full equivalence is claimed (L-310).

## 10. Code and fingerprints

The subset pins, per country: the configuration and code fingerprints of every scientific phase; the orchestration and generator sources; the configuration files that no phase reads; the environment; the input manifests and climate records. The digest is produced only by `scripts/maintenance/preregistration_digest.py`, after every listed input has been read and matches. The aggregate and the per-key values are recorded in the annotated tag message, not in this document; this document is outside the digest. From the creation of the tag, a change to a selector is a deviation that needs the owner's verdict. The guard compares what is on disk, not what a process has loaded (L-309). It runs before a decision phase executes, not when one is resumed (L-244); in an official run resumed phases are covered by other checks:

- before any phase runs or resumes, every pinned raw input of the needed phases and, in an official run, every climate file of the F4 phases is read and compared by SHA-256, with no hash kept from another process (M-F4-08, M-F4-09);
- before a phase is resumed, its input gate runs again and its registered artifacts are compared with their recorded SHA-256;
- the finalizer re-reads the artifacts of every phase of the scope and compares the live digest of each country with the tag.

What this does not prove: a resumed output is not shown to have been computed from the inputs verified now (L-311). A direct call of a build function has none of these checks and is **not supported** for an official round.

## 11. Limitations and exclusions

`docs/LIMITATIONS.md` is the full list. Those that bound the hypotheses most:

- The fleet is a static counterfactual, not a forecast (L-286, L-287); demand is supply-only (L-288).
- `C_m` uses gross technical potential; solar and wind potentials are computed independently and may count the same land twice (L-291, L-292, L-298).
- The favourable classes of rule I come from the ensemble that evaluates it (L-295).
- Exposure to extremes enters neither selection nor H5 (L-296); there is no cost-premium threshold (L-297).
- Hydro has no energy conversion in the main result (L-289); no transmission, storage or regional demand is modelled (L-290).
- GEM coordinates are approximate for much of the Indian fleet (L-261, L-273).
- **OQ-132 (open).** Solar and wind plants outside the F3 candidate cells have no F4 forcing row and no sensitivity (L-282). The share of the fleet in that case is not known today; it will be measured in Session 8B, on the official run. It does not block this pre-registration, because the measurement depends on that run.
- F5, M1 and M2 tables record no content digest of their own; F7 records their file hashes (L-308).
- Resumed outputs: the current inputs are verified, not those of the original execution (L-311).

Open questions that no rule of H1 to H5 depends on: OQ-097, OQ-098, OQ-099 to OQ-103, OQ-106, OQ-131.

## 12. Official execution and closing

- One official invocation: `python main.py BRA IND PRT --official --real-run --phases climate_evaluation,external_validation,hazard_context --rerun data_acquisition,data_quality_audit,external_inputs,grid_alignment,siting_layers,land_eligibility,climate_forcing,hazard_context,hydrology_forcing,technical_potential,lcoe_modeling,external_validation,fleet_risk,supply_gap,adaptive_expansion,climate_evaluation`, covering the three countries and, through the dependencies of the three targets, the 16 phases of `config/official_scope.yaml`. Without `--real-run` the invocation is refused, because it asks for `external_validation` on real countries. `external_validation` feeds no phase of the scope (D-F7b-005). F4 is the v2 chain; scale 0.05 degree.
- The official invocation **re-executes all 16 phases** (`--rerun`, DEC-155), so no official product is a resumed output of an earlier run. An interrupted round is started again with the same command. This is a rule of the procedure: the finalizer itself also accepts resumed phases.
- A partial run is allowed for development and recovery. Its F7 products are `provisional` with `official_eligible: false` and are never the official result.
- `official_round.complete: true` is written only by the finalizer, after: all countries and phases successful or resumed with verified manifests, fingerprints and artifact hashes; the whole matrix of members and scenarios; the live digest of each country equal to the tag; no error or refusal. Official F7 copies are written under `official/<invocation_id>/` and are not overwritten by later runs.
- F8 refuses official publication while the declaration is incomplete (to be implemented and validated with F8).
- Outside the official invocation, resumed phases are not re-executed and keep their original provenance; memory settings are recorded per country and phase.
- A change that a result would motivate is made after the official round, as a declared deviation from this pre-registration.
