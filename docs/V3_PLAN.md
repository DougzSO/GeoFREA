# V3 plan: the GeoFREA platform

Written 2027-01-01 against commit `91b728b` of `main`. Owner: Douglas. This file holds the design of V3 and the commands for Claude Code, in execution order. The method stays in `docs/METHODOLOGY.md`; the operational state of the phases stays in `docs/STATUS.md`. The checklist below is the only place that records which V3 command is done.

## 1. Checklist

States: `[TODO]`, `[DONE YYYY-MM-DD]`, `[BLOCKED: reason]`. Rules in section 7.

**Stage A. Groundwork**

- [DONE 2027-01-01] V3-01 Preflight and registration of the plan (1,178 files of F4 to F8 and M1 to M3 match the rebuilt index, 0 divergences; 15 of 15 official products intact; DEC-167 registered)
- [DONE 2027-01-01] V3-02 Audit of the data the platform can show (report outside the repository; reduced LCOE form holds; 10 findings for the plan)
- [DONE 2027-01-01] V3-03 Licence matrix and decision sheet (reports outside the repository; D2 option A barred by rule 6; 4 questions drafted, not sent; OQ-143 to OQ-146)
- [DONE 2027-01-01] GATE G1: owner verdicts on D1 to D6 and D8 as recommended, D2 = B with a condition (DEC-173); D7 stays open until G2

**Stage B. Data bundle**

- [DONE 2027-01-01] V3-04 Bundle contract and web boundaries (contract, models, schema; Natural Earth admin 1 acquired by script; regions matched by exact code: BRA 24/24, PRT 18/18, IND 29/31, the two unmatched under OQ-147)
- [DONE 2027-01-01] V3-05 Exporter: country, region and world-map tables (contract 1.1.0, DEC-175; run in BRA, PRT and IND: 113,259 cells compared, 0 differences, two runs identical)
- [DONE 2027-01-01] V3-06 Exporter: cell layers and supply-curve input (DEC-177; reduced form and median identity at 1e-15, bins within 0.51% of the F6 curve, bundle 29.6 MB; per-member CF files moved to V3-12)
- [DONE 2027-01-01] V3-07 Real bundle for BRA, PRT and IND (75 files, 29.6 MB, valid; 15 of 15 values traced; private, outside Git; lock file generated locally)

**Stage C. Site**

- [DONE 2027-01-01] V3-08 Hugo skeleton, design and CI build (synthetic contract in web/ until V3-04; Hugo 0.174.0 and Node 26.15.1 pinned, verified locally with 0.169.0 and 24.15.0; workflow validated only on GitHub after the push)
- [DONE 2027-01-02] V3-09 Home page with the world map (real bundle online at dougzso.github.io/GeoFREA; five tabs above the map: Supply gap, Worst member, Members with a loss, Capacity assessed, Fleet risk; contract 1.3.0; map approved by the owner 2027-01-02; DEC-180 to DEC-183)
- [DONE 2027-01-01] V3-09P Early preview online in a separate repository, synthetic data only (DEC-168 to DEC-171): https://dougzso.github.io/geofrea-platform/
- [DONE 2027-01-01] V3-10 Country page shell, map engine and URL state (DEC-178; seven tabs, cell and regional map, state in the URL; Overview and Potential show data, the other tabs a designed "later" state)
- [DONE 2027-01-01] V3-11 Tabs Overview and Fleet and gap (DEC-179; contract 1.2.0; every displayed number equals its cell in BRA, IND and PRT over four scenarios)
- [DONE 2027-01-02] V3-12 Tabs Climate and Potential (DEC-184, DEC-185; contract 1.5.0: interactive climate map over the F4 forcing grid plus lossless WebP figures)
- [DONE 2027-01-02] V3-13 LCOE kernel in the browser (DEC-186; 15 vectors within 1e-9, 24 ms for the largest country, no worker)
- [DONE 2027-01-02, except the timing on the owner's computer] V3-14 Tab Cost, with adjustable parameters (DEC-187; contract 1.6.0 carries the fixed parameters)
- [TODO] V3-15 Tab Expansion
- [TODO] V3-16 Tab Data and limits, compare page, glossary and downloads

**Stage D. Release**

- [TODO] V3-17 Adding a country without touching code
- [TODO] V3-18 Quality review
- [DONE 2027-01-01] V3-19 Deployment workflow, without publishing (DEC-180): `deploy.yml` (manual, hash check, `production` approval), `docs/platform/RELEASE.md`, Release notes draft; no Release, no Pages, no real data created
- [PARTIAL 2027-01-01] GATE G2: owner authorized publishing with real data; scope world map, Overview and Fleet and gap (DEC-180); Release, Pages and deployment still need one authorization each
- [TODO] V3-20 Launch

## 2. What V3 is

A public, static website, in the spirit of the Climate Action Tracker (CAT), that explains what climate change does to the solar and wind supply of a country and lets a visitor explore the results.

1. **Home**: a world map colored by one metric, with three or four short explanatory texts. Countries without GeoFREA data are gray.
2. **Country page**: opens on click. Results are organized in tabs, each with one question, one main map or chart and a short text.
3. **Adjustable parameters**: in the Cost tab, moving a control recomputes the map in the browser.

The visitor is assumed to be curious and not a specialist. Each view answers one question in plain words first and offers the technical detail second.

### What V3 does not do

- It does not change the method, the hypotheses or the official round `20261216T023657Z-699973b1`. The site is a reader of frozen results.
- It does not rerun the pipeline online. There is no server.
- It does not reorganize `outputs/`, remove dead code or test other resolutions. Those items of `docs/V3_BACKLOG.md` need a new official round or new references, so they come after the launch (section 9). The bundle of Stage B isolates the site from the present folder layout, so the later reorganization will change the exporter only.

## 3. The world map metric

### Why the CAT logic cannot be copied

CAT grades countries against external benchmarks: the Paris 1.5 degree limit, modelled domestic pathways and fair share. GeoFREA has no such benchmark. A scale from "insufficient" to "compatible" would be a judgment that no GeoFREA result supports, and a composite index would need weights with no source, which RQ4 already sets out to avoid. The map must show a physical result.

### Proposed metric (decision D1)

**Climate shift of the fleet**: the change in the annual energy of the operating solar and wind fleet under the climate of 2041-2070, relative to 1995-2014.

| Element | Definition |
|---|---|
| Value | `delta_e_relative` of the table `supply_gap_members`, scenario `F0`, `row_kind = ensemble` (median of the members) |
| Color | agreement on the sign, from `share_negative`, `share_positive` and `n_members_found` of the same row |
| Selector | solar and wind together (`solar_wind`), solar, wind |
| Shown beside the value | members on each side, worst case, share of installed capacity assessed (L-314) |

It is the direct national answer to RQ0, it is already persisted by M2, and it needs no new calculation.

| Class | Rule | Color |
|---|---|---|
| Loss in every member | share negative = 1 | dark orange |
| Loss in most members | share negative >= 2/3 and < 1 | light orange |
| No agreement on the sign | neither side reaches 2/3 | pale neutral with pattern |
| Gain in most members | share positive >= 2/3 and < 1 | light blue |
| Gain in every member | share positive = 1 | dark blue |
| No data | country absent from the registry | gray |
| Not evaluable | registered, metric null | gray with pattern |

The 2/3 limit is rule U-09, already in the method. The limit of 1 is unanimity. No threshold is invented. Orange and blue avoid the reading "bad and good" of red and green and remain distinct for most color-blind readers; V3-18 checks it.

### Limits that the page must state

- **Color shows agreement, not size.** A robust change of +0.4% gets a gain color. The number is therefore always written next to the color.
- **Some classes hang on one member.** In the results read for this plan (F0), BRA solar has 10 of 15 members positive and IND wind 10 of 15 negative: exactly at the limit. The page shows the count, never only the class.
- **The 15 members are 5 models under 3 SSPs.** They share models, so 10 of 15 is not a probability.
- **Coverage is uneven.** IND wind describes 58 units and 9.4% of installed capacity. The coverage is printed with the value.
- **Hydro is outside the metric.** It is evaluable only in BRA (L-313), so the metric is not the change of the national supply (L-289).
- **Three colored countries in a gray world look empty.** The home therefore also has a card for each country below the map, and the registry supports the state `in_preparation`.

## 4. Country page

| Tab | Question | Main content | Source |
|---|---|---|---|
| Overview | What changes in this country? | key figures, three sentences, coverage and caveats | M1, M2, F5 |
| Climate | How do sun, wind and heat change? | maps of change by SSP with model agreement; runoff where evaluable | F4, `climate_maps` |
| Fleet and gap | Where does the fleet gain or lose, and is there a deficit? | regional map by class, members as dots, scenarios F0 to F3, national against regional deficits | M1, M2 |
| Potential | How much could be built, and where? | map of capacity factor, national totals, land scenario selector | F3, F5 |
| Cost | What would it cost if the assumptions changed? | adjustable LCOE map and supply curve | F6 |
| Expansion | Where would new plants cover the gap? | regions chosen by rules B0 and I, coverage states, `rho` | M3 |
| Data and limits | How far can I trust this? | sources, limitations, state of H1 to H5, downloads, citation | records |

### What a visitor can change

| Control | Effect | Mode |
|---|---|---|
| Technology, SSP, climate model or ensemble | swaps the layer | precomputed |
| Land scenario (restrictive, central, permissive) | potential | precomputed |
| Fleet scenario F0 to F3 | fleet and gap | precomputed |
| CAPEX, fixed O&M, WACC, lifetime, degradation, line cost, bay cost, grid tortuosity | LCOE map and supply curve | recomputed live |
| Presets S00, S15, S16 | sets the eight controls above | recomputed live |
| Exclusion rules, land-use factor, power density, resolution | needs F3 to F5 again, or has no registered range | not offered; explained in the text |

The eight live parameters are those of `SCENARIO_PARAMETERS` in `src/geofrea/lcoe_modeling/scenarios.py`: they have registered ranges, and F6 checks that the LCOE is monotone in each one. A parameter without a range in a country is not live there: IND has no range for the line cost (no scenario S09, D-F6-032), so it offers seven controls. The ranges are read from the bundle per country; no code assumes eight (V3-02, finding 5). Each slider is limited to its registered range and shows its source and tier.

**The parameters change cost only.** They do not change the world map, the fleet, the gap or the M3 portfolios. The Cost tab says so next to the controls.

### Why live recomputation is feasible

In the central case the land area of a cell cancels out of the LCOE. With road cost and transmission loss at zero, the kernel reduces to:

```
LCOE = opex_var + [ 1000*capex*(1 + opex_fixed_frac*A_o) + C_bay/P_ref + D_sub*c_line*tau_grid/P_ref ]
                  / ( 8760 * CF * A_e(zone) )
```

Only the capacity factor, the distance to the substation and the degradation zone vary by cell. This form was compared with `lcoe_block` on 20,000 random cells on 2027-01-01: largest relative difference 8e-16. The LCOE falls as CF rises, so for an odd number of members the median LCOE equals the LCOE at the median CF; the ensemble map therefore needs one layer, not fifteen. This was checked on the same random cells, not on real outputs: V3-06 and V3-13 repeat it on them.

## 5. Architecture

```
GeoFREA_data/outputs (frozen, official round)
   |  src/geofrea_platform          Python, reads through ArtifactReader, checks SHA-256
   v
bundle (JSON, float32 binaries, PNG) + bundle manifest
   |  GitHub Release asset, pinned by SHA-256 in web/bundle.lock.json
   v
web/ (Hugo + TypeScript)  ->  GitHub Actions  ->  GitHub Pages
```

| Choice | Reason |
|---|---|
| Hugo | Good fit for texts, two languages and one page per country from a registry. It does not make maps interactive: that is TypeScript, compiled by Hugo itself (`js.Build`), so no second framework is needed. |
| `d3-geo`, `d3-zoom` and one canvas | The grid is regular: one canvas pixel per 0.05 degree cell draws a whole country without tiles, map keys or external servers. |
| Same repository, folder `web/` | Site and method share version, tests and history. |
| Data outside Git | The repository is public, so a commit is already a publication. The rule "no data under the repository root" also stays valid. |
| GitHub Pages | Free and static. Limits: site up to 1 GB, soft bandwidth limit of 100 GB per month, deployment timeout of 10 minutes, no commercial use. |

Ideas included beyond the request: the state of the controls in the URL, so that a view can be shared or cited; a compare page; a glossary with tooltips; a bundle version shown on every page, as CAT does with its dated updates; downloads with provenance.

## 6. Decisions for the owner (gate G1)

Claude Code never decides these. V3-03 brings the evidence; the verdicts enter `docs/DECISIONS.md`.

| Id | Question | Recommendation | Reason and risk |
|---|---|---|---|
| D1 | World map metric | Section 3 | The alternative of coloring by size needs class limits with no source. |
| D2 | Which cell-level data may be public? (A) everything, including capacity per cell; (B) CF, distance and zone per cell, with capacity only in aggregated bins; (C) regional tables and PNG maps only | B | `docs/PUBLICATION.md` bars files that reproduce WDPA, GADM or FABDEM cell by cell. Capacity per cell derives from all three. B keeps the live map and avoids publishing that layer, but the set of candidate cells still reveals where some eligible land exists. C removes the live map. |
| D3 | Hosting and address | GitHub Pages of this repository | No cost. The address is public from the first deployment. |
| D4 | Languages | English as default, Brazilian Portuguese from the first version | Adding a language late costs more than keeping texts in translation files from the start. |
| D5 | Boundaries | Natural Earth, de facto lines, disputed lines dashed, with a disclaimer | GADM cannot be redistributed. Natural Earth also offers national points of view, which matters for India. |
| D6 | Values outside the registered ranges | Not allowed | Outside the range there is no source and no monotonicity check. |
| D7 | When to publish | After deciding which articles use these results | A public site discloses results before the papers. Check the prior-disclosure policy of the target journals. Until then the site runs locally. |
| D8 | National supply curve for parameter sets other than S00 | Allowed, labeled "exploratory, not a result of the official round" | L-316 says that S15 and S16 are not aggregated nationally. A live national curve touches that limitation, so it needs an explicit verdict. |

## 7. Execution rules for Claude Code

To start a command, the owner sends: `Read docs/V3_PLAN.md and execute the first [TODO] item. Only that one.`

1. `CLAUDE.md` applies in full. Where this plan and `CLAUDE.md` disagree, stop and report.
2. One command at a time. Before starting, compare its text with what the earlier commands produced. If something no longer fits, propose the edit of this plan and stop.
3. Nothing in the official round, the manifests, the references or the preregistered configuration is modified. At the end of each command that touches `src` or `config`, prove with `python main.py <ISO> --phases <phase> --plan` that no phase became stale.
4. No number is typed by hand in a text or a page. Every number comes from the bundle.
5. A null value is shown as `--` with its reason, never as zero.
6. No real data, and no file derived from real data, enters Git, a Release, an Actions artifact or a log before G1, and then only what D2 allows.
7. A missing source, threshold or definition becomes an entry in `docs/OPEN_QUESTIONS.md` with the owner's verdict pending.
8. **Closing a command.** Run its completion criteria and show the output of each. If all pass, change its line in the checklist to `[DONE YYYY-MM-DD]`, with the date read from the system clock (`python -c "import datetime; print(datetime.date.today())"`), and add one short clause of evidence. Close the documentation sync cycle. Present the diff and stop.
9. **Commit.** Only after the owner writes `Commit authorized for V3-NN`. The commit holds that command only, the checklist line included. Push has its own authorization.
10. If any criterion fails, the line does not become `[DONE]`. Use `[BLOCKED: reason]` when the next step is the owner's.
11. A gate becomes `[DONE]` only from an explicit verdict of the owner in the chat, recorded in `docs/DECISIONS.md`.

## 8. Commands

### V3-01: Preflight and registration of the plan

```
Objective: start V3 from a known state, with this plan registered in the governance documents.
Required attachments: CLAUDE.md, docs/STATUS.md, docs/V3_BACKLOG.md, docs/OPEN_QUESTIONS.md (OQ-013, OQ-072), this file.
Actions:
1. Report the branch, HEAD, uncommitted files, commits not pushed (70d62d0 was cited by a session and is not in
   origin/main at 91b728b) and the conclusion of the last CI run of each workflow. Do not fix anything.
2. Check that the official round is intact: compare the SHA-256 of the outputs of F4 to F8 and M1 to M3 with
   outputs/DATASET_INDEX.json for the three countries. List every divergence.
3. Add this file to docs/README.md. In docs/STATUS.md open the milestone V3-P "Platform", pointing to this file.
   Do not copy the checklist into STATUS.
4. Draft the DEC that opens V3 and moves OQ-013 out of DEFERRED_TO_V3. Draft only: the text goes to the owner.
5. Add to docs/DOC_SYNC_MAP.json the rules for the folder web/ and the package platform_export.
Expected output: preflight report in the chat; edited governance documents.
Completion criteria: lint_docs with 0 failures; doc_sync validate passes; zero divergences in action 2, or all of
them listed and the command marked BLOCKED.
Code mode: Compact
```

### V3-02: Audit of the data the platform can show

<!-- lint: skip -->
```
Objective: know what exists, with which keys, sizes and gaps, before designing any file format. Read-only.
Required attachments: output of V3-01; docs/phases of F3 to F8 and M1 to M3; docs/thesis_hub/02 and 03.
Actions:
1. For each tab of section 4, list per country the artifact key of the manifest, the file, the schema version,
   the columns needed, the rows and the null count. Mark what does not exist.
2. Count the candidate cells per country, technology and land scenario, and those with fewer than 15 members.
3. Report, for each of the three countries, the row of supply_gap_members of section 3 for solar_wind, solar and wind:
   value, share_negative, share_positive, n_members_found, worst case. Apply the classes of section 3.
4. Confirm in the real configuration that the central road cost and the transmission loss are zero (L-054). If not,
   the reduced LCOE form of section 4 does not hold: say so and stop.
5. Read the values of M3 that no session has read: m3_h4, m3_rho, m3_regions, m3_supply_curve and m3_h3_coverage.
   Count the states by country, rule, pooling and fleet scenario. Explain from code and data, not by assumption, why
   rule I has 950 uncoverable rows against 410 comparable ones, and why IND concentrates 712 of them.
6. List the existing PNG maps per country, and say which tab could use each.
Expected output: data_audit.md in D:\Douglas\DOUTORADO\_notas_geofrea\v3_02\, outside the repository (owner verdict 2027-01-01: a report with values derived from real data stays out of Git).
Completion criteria: every tab has an artifact key or an explicit "does not exist"; every number in the report has the
file and the filter that produced it; no file of the repository changed.
Code mode: Compact
```

### V3-03: Licence matrix and decision sheet

<!-- lint: skip -->
```
Objective: give the owner what is needed to decide D1 to D8. No site code.
Required attachments: data_audit.md, THIRD_PARTY_NOTICES.md, docs/PUBLICATION.md, docs/LIMITATIONS.md.
Actions:
1. For each layer of the audit, list every source in its chain and classify it: public as it is; public with a given
   licence; public only when aggregated; not public. Quote the rule applied. In doubt, classify as not public and open
   the question.
2. Answer specifically: the origin of dist_sub_km (OpenStreetMap, grid.gpkg or both) and the effect of ODbL;
   what the set of candidate cells reveals about WDPA and FABDEM; whether regional sums that include GEM records under
   CC BY-NC can be shown; whether the non-commercial terms are compatible with the licence planned for the bundle.
3. Measure, without writing to the repository, the size of options A, B and C of D2 for the three countries.
4. Measure how far the Natural Earth outline is from the country mask, per country, by polygon intersection, and list
   the level-1 regions of M2 with no match in Natural Earth. Show the India case on a map.
5. Write the decision sheet: one page with D1 to D8, evidence, options, recommendation and what each choice blocks.
6. Draft the questions to send to UNEP-WCMC, GADM and the University of Bristol, if D2 depends on them. Do not send.
Expected output: licence_matrix.md and decision_sheet.md in D:\Douglas\DOUTORADO\_notas_geofrea\v3_03\ (outside the repository, as they derive from real data).
Completion criteria: 100% of the layers of the audit classified; no layer without a rule or an open question.
Code mode: Compact
```

**GATE G1.** Stage B starts only with D1 to D6 and D8 decided. D7 may stay open until G2.

### V3-04: Bundle contract and web boundaries

<!-- lint: skip -->
```
Objective: fix the format between Python and the site before writing either side.
Required attachments: decisions of G1, data_audit.md, licence_matrix.md.
Actions:
1. Write the contract docs/platform/BUNDLE_CONTRACT.md: files, fields, units, types, nulls, size limits, version. Minimum:
   - registry of countries: ISO3, names by language, state (available, in_preparation), technologies evaluable;
   - world metric; tables by country and region; parameters with nominal value, range, unit, source and tier;
   - cell layers in float32 on a regular grid, with origin, step, rows, columns and null value;
   - manifest: bundle version, run id, methodology version, code commit, SHA-256 of each source and each output,
     licence and attribution of each file.
2. Create Pydantic models for the contract in the new package src/geofrea_platform (outside src/geofrea, DEC-174), and a JSON Schema generated from them.
3. Acquire by code the boundaries of D5, countries and level-1 regions, with URL, access date and SHA-256 in a manifest,
   following scripts/data/acquire_natural_earth.py. Simplify them for the web. If the URL fails, look for the official
   mirror and report it.
4. Build the table of correspondence between the M2 regions and the web regions. An unmatched region is reported, never
   matched by approximate name without the owner's approval.
5. Keep platform_export outside src/geofrea (package src/geofrea_platform): inside it, the module would count as wiring of the pre-registered digest.
Expected output: contract, models, schema, acquisition script, correspondence table, tests.
Completion criteria: a valid example passes and one broken example per rule fails; 100% of the M2 regions matched or
listed for a verdict; --plan shows no stale phase.
Code mode: Automatic
```

### V3-05: Exporter of country, region and world-map tables

```
Objective: produce the light part of the bundle from the official round, without recomputing any scientific quantity.
Required attachments: BUNDLE_CONTRACT.md, data_audit.md, src/geofrea/core/artifact_reader.py.
Actions:
1. Read through ArtifactReader where the manifest has an artifact key. The other tables of M1 to M3 and F7 have no key (one key per phase) and are read by path, each checked against the SHA-256 of DATASET_INDEX.json, which the exporter first verifies against the disk (V3-02, finding 9). Accept only the official round: the id in outputs/official_round.json and the hashes of its official products; never the run_id of the country manifest, which records the reruns of 2026-12-29. Another id raises an error.
2. Export the world metric, with class, member counts, worst case and coverage. The coverage of solar_wind is not a persisted row: derive it from the solar and wind rows of supply_gap_coverage (units and capacity summed) and test it. Implement the classes of D1 in one pure
   function, with tests at 9, 10, 14 and 15 of 15 members on each side, with fewer members found and with null.
3. Export the tables of Overview, Fleet and gap, Potential and Expansion, with the states of each table kept as they are.
4. Export the parameters and ranges from the values resolved by F6, in 2024 USD, and the texts of the limitations each
   tab cites.
5. Write to GEOFREA_DATA_DIR/platform/<bundle version>/, never to the repository.
6. Test with a small synthetic world built from the row models of the phases. No real data in tests.
Expected output: exporter, command-line entry, tests.
Completion criteria: each exported value equals its source in the three countries (automatic comparison, zero
differences); a changed source file makes the exporter stop; two runs give the same hashes.
Code mode: Automatic
```

### V3-06: Exporter of cell layers and supply-curve input

<!-- lint: skip -->
```
Objective: produce the layers of the interactive maps, within D2.
Required attachments: BUNDLE_CONTRACT.md, decision D2, src/geofrea/lcoe_modeling/kernel.py, output of V3-05.
Actions (written for option B; for A or C, propose the edit of this command before starting):
1. Export per cell: CF of m0; median, minimum and maximum CF of the 15 members; CF per member in separate files loaded on
   demand; distance to the substation; degradation zone. Cells with fewer than 15 members carry a flag.
2. Export capacity only in bins of CF, distance and zone, per member and land scenario, never per cell.
3. Check the reduced form of section 4 against lcoe_summary of F6 for S00, S15 and S16 in every cell and member, by
   blocks, within the memory rules of CLAUDE.md.
4. Check that the LCOE at the median CF equals the median of the 15 LCOEs in the cells with every member.
5. Compare the supply curve from the bins with the curve of F6 at S00. Criterion: at every step of 1 USD/MWh the
   cumulative energy differs by at most 1% of the national total. If it fails, refine the bins and report the size.
6. Write reference vectors for V3-13: synthetic cells and parameters, with the LCOE of the Python kernel. They go to the
   repository because they hold no real data.
Expected output: layers, reference vectors, tests, cell_layers.md with the measurements in D:\Douglas\DOUTORADO\_notas_geofrea\v3_06\ (outside the repository).
Completion criteria: largest relative difference of action 3 at most 1e-6 (float32 input); actions 4 and 5 pass in the
three countries; no exported file holds eligible area, excluded area or capacity per cell.
Code mode: Automatic
```

### V3-07: Real bundle for BRA, PRT and IND

```
Objective: generate and validate bundle 1.0.0-rc1, still private.
Required attachments: outputs of V3-05 and V3-06, licence_matrix.md.
Actions:
1. Generate the bundle for the three countries, recording time and peak memory.
2. Write a validator that checks schema, hashes, units, physical ranges, nulls, attribution per file and, against the
   licence matrix, that no barred layer is present.
3. Choose five values per country, covering the tabs, and trace each from the bundle to the source parquet.
4. Report the size per file, per tab and in total.
Expected output: bundle in GEOFREA_DATA_DIR/platform/, validation report, web/bundle.lock.json with version and SHA-256.
Completion criteria: the validator passes in the three countries in the same run; 15 of 15 traced values match; total
size below the limit of GitHub Pages.
Code mode: Automatic
```

### V3-08: Hugo skeleton, design and CI build

```
Objective: an empty but navigable site, built by CI with synthetic data.
Required attachments: BUNDLE_CONTRACT.md, decisions D3 and D4.
Actions:
1. Create web/ with Hugo extended and no third-party theme. Pin the versions of Hugo, Node and the actions at the
   current stable releases, read from the official pages, and record them in one file.
2. Generate one page per country from the registry. No template names a country.
3. Put every text in translation files for the languages of D4. A missing key fails the build.
4. Define the visual identity as CSS variables: colors, type, spacing, map palettes. Use the palettes of the style guide
   in docs/figures where they fit. Do not reuse the CAT logo, texts, layout or colors.
5. Create the workflow that installs, tests and builds the site with the synthetic bundle on each pull request and on
   pushes that touch web/. It does not deploy. Add the generated folders to .gitignore.
6. Write web/README.md: how to run locally with the real bundle and with the synthetic one.
Expected output: site skeleton, workflow, README.
Completion criteria: clean build with the synthetic bundle, no warning; links valid under the project base path and
under the root; the build fails when a translation key is removed (test).
Code mode: Automatic
```

### V3-09P: Early preview online (DEC-168, DEC-169)

```
Objective: the owner sees the skeleton and the home page online while the site grows, in a separate repository that
holds only the synthetic preview (DEC-169).
Required attachments: output of V3-08, DEC-168 and DEC-169.
Local steps (done by Claude Code, no external act):
1. web/scripts/check_preview.mjs: fails on any file that is not HTML, CSS or XML, on a marker of real data (round
   identifier, result artifact names, data file references, codes BRA, PRT, IND) and on a page without the banner.
2. web/scripts/export_preview.mjs: writes the files of the preview repository (source, synthetic bundle, LICENSE, README,
   Pages workflow web/preview/pages.yml, manual trigger only) to an empty folder.
3. Tests of both, including an export that builds and passes the check.
External acts, each needing its own written authorization of the owner, in this order:
4. Create the public repository (geofrea-platform, DEC-170) and push the exported files.
5. Enable GitHub Pages with build_type workflow.
6. Run the workflow pages.yml by hand (each deployment).
7. After each deployment, download the published site and run check_preview.mjs on it; record the SHA and the result
   in docs/DECISIONS.md.
Completion criteria: the address serves the preview; the check of step 7 finds nothing; the preview is recorded.
   Real data stay blocked until G1 and G2 (V3-20); this repository is not pushed for the preview.
Code mode: Compact
```

### V3-09: Home page with the world map

```
Objective: a visitor understands in one screen what the map shows and clicks on a country.
Required attachments: section 3 of this plan, decision D1, output of V3-08.
Actions:
1. Draw the world map from the web boundaries, colored by the class of the metric, with the legend always visible.
2. Country with data: tooltip with name, value, count of members, coverage; click or Enter opens its page. Without data:
   gray, tooltip "No GeoFREA data yet", no link. In preparation: its own style and no value.
3. Selector: solar and wind, solar, wind. Country search. One card per available country below the map.
4. Write the texts in both languages: what GeoFREA is; how to read the map; what the map does not say; where the numbers
   come from. At most 60 words each. The limits of section 3 are all present on the page.
5. Offer the same content as an accessible table.
Expected output: home page and tests.
Completion criteria: an automatic test compares color, value and class of each country with the bundle, in the three
selections; navigation by keyboard works; no number in the translation files except dates and definitions.
Code mode: Automatic
```

### V3-10: Country page shell, map engine and URL state

```
Objective: one map component and one tab structure, used by every tab.
Required attachments: BUNDLE_CONTRACT.md, outputs of V3-08 and V3-09.
Actions:
1. Create the header (name, metric of the home, bundle version) and the seven tabs. Each tab loads its data on opening.
2. Create the cell map: canvas with one pixel per cell, scaled with the cosine of the central latitude, zoom, pan, value
   under the cursor, scale bar, legend with unit, outline of country and regions. And the regional map, with the same
   interface.
3. Keep the state (tab, technology, SSP, model, land, fleet, parameters) in the URL. An invalid value returns to the
   default, with a notice.
4. Treat loading, error, null and not evaluable as designed states.
5. Attribution of the sources of the layer below each map, from the manifest.
Expected output: components and tests.
Completion criteria: a test places known synthetic cells at the expected pixel, including the corners; opening a copied
URL restores the same view; the page works at 360 px and at 1440 px of width.
Code mode: Automatic
```

### V3-11: Tabs Overview and Fleet and gap

```
Objective: show what changes in the fleet, where, and whether a deficit results.
Required attachments: data_audit.md, docs/phases/M1_fleet_risk.md, docs/phases/M2_supply_gap.md, output of V3-10.
Actions:
1. Overview: four to six key figures and three sentences built from templates by class and state, not by free text.
   Coverage and main caveats visible without a click.
2. Fleet and gap: regional map by class (favourable, adverse, indeterminate), one dot per member with the median marked,
   selector F0 to F3, national deficit against the sum of the regional deficits, with an explanation of the difference.
3. Hydro in its own block: indicator of discharge in BRA; in PRT and IND, the reason why it is not evaluable.
4. State on the page: modelled energy of a fixed fleet, neither observed generation nor forecast; indeterminate is not
   low risk; announced projects carry no probability of being built.
Expected output: two tabs, texts in both languages, tests.
Completion criteria: a test compares every displayed number with the bundle in the three countries and four scenarios;
no case with null shows zero.
Code mode: Automatic
```

### V3-12: Tabs Climate and Potential

```
Objective: show how the resource changes and how much could be built.
Required attachments: data_audit.md, licence_matrix.md, docs/phases of F4 and F5, output of V3-10.
Actions:
1. Climate: maps of change of radiation, wind and temperature by SSP, with agreement between models. Use the interactive
   layer where the bundle has it and the existing PNG where it does not. The window 2071-2100 exists only for climate
   maps and is labeled as sensitivity.
2. Potential: map of CF, national capacity and energy, land selector, and a chart that separates the range due to land from
   the range due to climate.
3. State that the potential is gross, with no filter of grid, demand or acceptance, and that the land scenarios are
   limits and not a probability range.
4. Convert the PNGs to a lighter web format without changing the pixels of the map beyond compression. Keep the
   attribution.
Expected output: two tabs, texts, tests.
Completion criteria: totals equal to T-R2 in the three countries, two technologies and three land scenarios; every
image has alternative text and attribution.
Code mode: Automatic
```

### V3-13: LCOE kernel in the browser

```
Objective: reproduce the F6 kernel in TypeScript, proven before any interface uses it.
Required attachments: src/geofrea/lcoe_modeling/kernel.py, src/geofrea/lcoe_modeling/scenarios.py, reference vectors of V3-06.
Actions:
1. Implement the annuities, the reduced LCOE and the supply curve from the bins, as pure functions in double precision,
   with the limits at zero rate and the rule of zero energy of the Python kernel.
2. Refuse values outside the registered range of the country, a parameter that has no range there, a lifetime that is not whole and non-finite inputs.
3. Test against the reference vectors, the presets S00, S15 and S16 and the limit cases.
4. Run the computation outside the main thread of the page if a country takes more than 50 ms. Record the measurement.
5. Make CI regenerate the reference vectors with Python and compare them with the committed ones, so that a change of the
   Python kernel turns the site red.
Expected output: module, tests, CI step.
Completion criteria: largest relative difference to the Python kernel at most 1e-9 in the vectors; an error introduced on
purpose in the degradation term fails the tests.
Code mode: Automatic
```

### V3-14: Tab Cost, with adjustable parameters

```
Objective: the visitor changes an assumption and sees the map and the curve respond.
Required attachments: outputs of V3-10 and V3-13, decisions D6 and D8.
Actions:
1. Panel with the parameters that have a registered range in the country (eight in BRA and PRT, seven in IND): name in plain words, unit, nominal value, range, source, tier, and a one-sentence
   explanation. Presets: central, favorable, adverse. Button to return to the central case.
2. LCOE map and supply curve updated while the control moves. Option to show the difference from the central case.
3. Reading of the curve: the visitor chooses a cost and reads the energy available below it. No default cost is suggested
   and no judgment of viability is made.
4. Keep the color scale fixed while the parameters move; otherwise the change is invisible.
5. Notes always visible: access road not billed, so the central cost is a lower bound (L-054); cost range is not a
   probability; the parameters do not change climate, fleet, gap or expansion; the label of D8 when the set is not S00.
Expected output: tab, texts, tests.
Completion criteria: with S00, S15 and S16, map and curve match F6 within the tolerances of V3-06; the response to one
slider step stays below 100 ms for BRA on the owner's computer, measured and recorded.
Code mode: Automatic
```

### V3-15: Tab Expansion

```
Objective: show where new capacity would cover the gap, without hiding the cases where the rule does not cover it.
Required attachments: section on M3 of data_audit.md, docs/phases/M3_adaptive_expansion.md, output of V3-10.
Actions:
1. Before coding, propose in at most one page what the tab shows, given the real values and states read in V3-02, and
   stop for the owner's approval.
2. After the approval: map of the regions chosen, comparison between B0 (by cost) and I (favourable regions only), P0
   (no exchange between regions) as the main case and P1 as a hypothesis, coverage states as a category of their own.
3. Show uncoverable, zero gap and not evaluable with the same prominence as covered cases, and explain each in one sentence.
4. Write rho as a ratio between two costs for the same energy, with its state. No success threshold.
Expected output: approved proposal, tab, texts, tests.
Completion criteria: the sum of the states shown equals the total of the source table in every selection; a country with
no gap gets an explanation, not an empty map.
Code mode: Automatic
```

### V3-16: Tab Data and limits, compare page, glossary and downloads

```
Objective: make the site verifiable and citable.
Required attachments: docs/LIMITATIONS.md, THIRD_PARTY_NOTICES.md, docs/PUBLICATION.md, CITATION.cff, licence_matrix.md.
Actions:
1. Tab Data and limits: sources with licence and required credit, limitations of that country in plain words with the L-
   identifier, state of H1 to H5 as recorded by F7 (not supported and not evaluable included), run id and version.
2. Compare page: the same metric for the countries side by side, as profiles, with no ranking and no total score.
3. Method page: the pipeline in one diagram and up to six short blocks, with links to the repository.
4. Glossary used by the tooltips: LCOE, capacity factor, SSP, ensemble, WACC, gross potential and the others that appear.
5. Downloads only of what D2 allows, in CSV, each with its provenance, licence and suggested citation. No DOI is
   invented.
Expected output: tab, three pages, downloads.
Completion criteria: every source in the manifest appears in the credits; every technical term in the interface is in the
glossary; no barred file is reachable by URL in the built site (automatic test).
Code mode: Automatic
```

### V3-17: Adding a country without touching code

<!-- lint: skip -->
```
Objective: prove that the platform scales before launching it.
Required attachments: BUNDLE_CONTRACT.md, web/README.md.
Actions:
1. Search web/ and platform_export for ISO codes and country names outside data, translations and tests. Remove each one.
2. Add a second synthetic country to the test bundle, with one technology absent and hydro not evaluable. Build without
   editing code.
3. Test the state in_preparation. The owner decides which countries use it; none by default.
4. Write docs/platform/ADD_A_COUNTRY.md: from the raw data to the published page, with the cost of each step where it was
   measured and "not measured" where it was not.
Expected output: corrections, test, guide.
Completion criteria: zero country names in code; the synthetic country appears on the home, on its page and in the
comparison with changes in data files only.
Code mode: Automatic
```

### V3-18: Quality review

<!-- lint: skip -->
```
Objective: find errors before the public does.
Required attachments: local site with the real bundle, all the tests.
Actions:
1. Numbers: go through every page of the three countries in both languages and compare each displayed value with the source,
   by script. List the sentences that interpret a result and the record that supports each one.
2. Accessibility: automatic check at level WCAG 2.2 AA, keyboard only, color-blindness simulation of each palette,
   reading by screen reader of the home and of one tab.
3. Performance: measure the home and the heaviest tab on a simulated mobile connection. Targets: home below 1 MB
   transferred; each tab below 5 MB before optional members. They are engineering targets, not results.
4. Browsers: current Chrome, Firefox, Safari (WebKit) and Edge, on desktop and mobile.
5. Comprehension: prepare a script of five tasks for three to five people outside the field ("what does the color of
   Portugal mean?"). The owner applies it; record the answers without personal data.
6. Classify the findings as blocking or not. Fix the blocking ones only after presenting the list.
Expected output: quality_review.md in D:\Douglas\DOUTORADO\_notas_geofrea\v3_quality\ (outside the repository) and corrections.
Completion criteria: zero divergent numbers; zero blocking findings open; result of the comprehension test recorded or
marked as pending by the owner.
Code mode: Automatic
```

### V3-19: Deployment workflow, without publishing

<!-- lint: skip -->
```
Objective: leave publication one authorized click away.
Required attachments: decisions D2, D3 and D7, web/bundle.lock.json, licence_matrix.md.
Actions:
1. Create the deployment workflow: manual trigger only; download the bundle from the Release; check the SHA-256 of the lock
   file; run the bundle validator, the tests and the search for barred files; build; deploy to Pages in an environment that
   requires the owner's approval.
2. Least permissions per job. Actions pinned by commit SHA.
3. Prepare, without creating it, the Release of the bundle: name, notes, licence, credits, files.
4. Write docs/platform/RELEASE.md: publish, check, roll back to the previous version, take the site down.
5. Test the whole path with the synthetic bundle up to the step before the deployment.
Expected output: workflow, release draft as text, guide.
Completion criteria: a wrong hash stops the workflow (test); the run with the synthetic bundle is green; no Release, no
Pages site and no real data created.
Code mode: Automatic
```

**GATE G2.** The owner confirms D7, the quality review, the licence matrix and the text of the Release.

### V3-20: Launch

<!-- lint: skip -->
```
Objective: publish and check version 1.0.0.
Required attachments: verdict of G2, docs/platform/RELEASE.md.
Actions:
1. Generate the final bundle from the same round. Compare it with the rc: only version and date may differ.
2. With one authorization for each act: create the Release, enable Pages, trigger the deployment, create the tag
   platform-v1.0.0.
3. On the public address, repeat the test of numbers, links and barred files.
4. Update README.md, CITATION.cff (only the fields the owner confirms), docs/PUBLICATION.md and docs/STATUS.md.
5. Record in docs/V3_BACKLOG.md what was left out, with the reason.
Expected output: site online, post-launch report.
Completion criteria: the public site passes the three checks of action 3; the rollback of RELEASE.md was rehearsed.
Code mode: Automatic
```

## 9. After the launch

Each item gets its own plan. The order matters because the first one invalidates references.

1. **One technical window with a new official round**: `outputs/` layout, portable F1 keys, removal of unused definitions, slowdown of rivers and roads in BRA (OQ-095). Together, because each alone would already require new references. The amendment `prereg-v2-a4` already covers the F2a change of DEC-165; the others need their own verdict.
2. **Resolution sensitivity** at 0.025 and 0.1 degree (OQ-064, L-317). If the result changes the reading of a map, the site says so.
3. **New countries**, by the guide of V3-17.
4. **Live land-use factor and power density**: only after both have a registered range. Today `range` is null for both in the three countries, and the land-use factor is Tier 3.
5. **Individual plants on the map**, only for records whose licence allows it.
6. **Hydro in PRT and IND**, when a source resolves L-313.

## 10. Main risks

| Risk | Sign | Response |
|---|---|---|
| Publishing a barred layer | validator or licence matrix fails | nothing real leaves the computer before G1; automatic search in V3-07, V3-16 and V3-19 |
| The public reads agreement as probability, or gross potential as a plan | comprehension test of V3-18 | fixed notes next to the number, not on a separate page |
| Site and thesis show different numbers | comparison with F8 fails | one official round, hashes, no number typed by hand |
| Python and browser compute different costs | CI step of V3-13 | reference vectors regenerated at each change |
| Early disclosure harms the articles | D7 open | the site stays local until G2 |
| The platform consumes the time of the thesis | Stage C grows | minimum version: home, Overview, Fleet and gap, Cost, Data and limits; the other tabs may come later by the owner's decision |

## 11. References

CLIMATE ACTION TRACKER. **Rating system**. Available at: https://climateactiontracker.org/countries/rating-system/. Accessed on: 1 Jan. 2027.

GITHUB. **GitHub Pages limits**. Available at: https://docs.github.com/en/pages/getting-started-with-github-pages/github-pages-limits. Accessed on: 1 Jan. 2027.

GUTIÉRREZ, J. M. et al. Atlas. In: MASSON-DELMOTTE, V. et al. (ed.). **Climate change 2021**: the physical science basis. Cambridge: Cambridge University Press, 2021. p. 1927-2058.

HUGO. **Host on GitHub Pages**. Available at: https://gohugo.io/host-and-deploy/host-on-github-pages/. Accessed on: 1 Jan. 2027.

NATURAL EARTH. **Disputed boundaries policy**. Available at: https://www.naturalearthdata.com/about/disputed-boundaries-policy/. Accessed on: 1 Jan. 2027.
