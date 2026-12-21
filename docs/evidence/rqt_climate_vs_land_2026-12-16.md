# RQ-T: climate versus territory in the technical potential (post-analysis, 2026-12-16)

Status: **exploratory cross-cutting synthesis question, identified as a post-analysis**. It is not a hypothesis, it is not part of `prereg-v2` or of its amendments, and it creates no confirmatory inference. It adds no code, no phase and no output to the pipeline. It reads the official V2-5 results only.

## Question

To what extent and in what way are the estimates of technical potential of solar PV and onshore wind influenced, separately and in interaction, by the variability of the climate conditions and by the assumptions of land availability, use and restriction, and how do these sensitivities differ among countries and technologies?

## Relation to the research questions

RQ1 (potential comparable across countries) and RQ3 (effect of the SSPs on potential and cost) each cover one side. The thesis output T-R2 already reports, for each country and technology, the range across the 15 climate members and the interval across the three land scenarios, but no research question asks for their relative size or their interaction. RQ-T makes that comparison explicit. It links RQ1 and RQ3 and feeds RQ5 (differences among countries). It supports RO1 and the paper "climate versus territory" (planning folder of the articles).

## Data and design (official outputs, read only)

- Source: `f7_members_<ISO>.parquet` of the official round `official/20261216T023657Z-699973b1` (metric F5.E energy in TWh/yr and F5.P capacity in GW, from `potential_aggregates` at 0.05 degrees).
- Design: 3 land scenarios (`restrictive`, `central`, `permissive`) x 15 climate members (5 ISIMIP3b GCMs x SSP1-2.6, SSP3-7.0, SSP5-8.5, window 2041-2070) plus the reference member m0 (1995-2014).
- Capacity (GW) does not depend on the climate member (F5.P is constant across the 15 members), so the climate effect is read on energy (TWh/yr) and on the capacity factor.

## Method

1. Climate variability with the land scenario fixed: range (max minus min) of the 15 members within each land scenario, in TWh/yr and as a share of the reference member m0 of that scenario.
2. Land sensitivity with the climate fixed: the three land scenarios at the reference member m0: absolute range and the ratio permissive over restrictive.
3. Interaction: a descriptive two-way decomposition of the 3 x 15 future design. There is no replication and the model is deterministic, so the residual of the additive model is the interaction exactly. The decomposition is done on energy and on its logarithm (a multiplicative model: no interaction means the climate effect is proportional across land scenarios). Shares of the sum of squares are descriptive; they are not a causal attribution and they depend on the levels chosen (three land scenarios chosen as bounds, 15 members chosen by design, not draws from a distribution).

Script and tables: `D:\Douglas\DOUTORADO\_notas_geofrea\audit_clima_territorio\` (`climate_vs_land.py`, `climate_vs_land_matrix.csv`, `climate_vs_land_summary.csv`, `climate_vs_land_variance_decomposition.csv`). Nothing was recomputed in the pipeline.

## Results

| Country | Technology | E at m0, central (TWh/yr) | Climate range, central (TWh/yr) | Climate range, % of m0 | Land range at m0 (TWh/yr) | Permissive / restrictive at m0 | Land range / climate range |
|---|---|---:|---:|---:|---:|---:|---:|
| BRA | solar | 26,741.6 | 1,233.2 | 4.6 | 69,413.3 | 11.2 | 56.3 |
| BRA | wind | 2,712.2 | 965.3 | 35.6 | 7,744.6 | 16.3 | 8.0 |
| IND | solar | 1,331.6 | 108.2 | 8.1 | 7,647.4 | 22.6 | 70.7 |
| IND | wind | 331.5 | 37.1 | 11.2 | 1,198.0 | 13.1 | 32.3 |
| PRT | solar | 247.3 | 9.8 | 4.0 | 854.6 | 17.5 | 87.2 |
| PRT | wind | 52.2 | 9.5 | 18.2 | 167.4 | 22.4 | 17.6 |

Descriptive decomposition of the 3 x 15 design, share of the total sum of squares (energy, then log energy):

| Country | Technology | Land | Climate | Interaction | Land (log) | Climate (log) | Interaction (log) |
|---|---|---:|---:|---:|---:|---:|---:|
| BRA | solar | 0.9996 | 0.0003 | 0.0002 | 0.9998 | 0.0002 | 0.0000 |
| BRA | wind | 0.9790 | 0.0120 | 0.0090 | 0.9937 | 0.0063 | 0.0000 |
| IND | solar | 0.9984 | 0.0008 | 0.0008 | 0.9995 | 0.0005 | 0.0000 |
| IND | wind | 0.9972 | 0.0015 | 0.0013 | 0.9989 | 0.0010 | 0.0000 |
| PRT | solar | 0.9997 | 0.0002 | 0.0001 | 0.9999 | 0.0001 | 0.0000 |
| PRT | wind | 0.9933 | 0.0037 | 0.0030 | 0.9981 | 0.0019 | 0.0000 |

Reading, conditional on the design:

- In the six country-technology cases the spread of the potential across the land scenarios is between 8 and 87 times the spread across the 15 climate members. The land assumptions dominate the potential; the climate shifts it by 4 to 36 percent of the reference value, the largest for wind (BRA 35.6%, PRT 18.2%).
- Wind is more sensitive to climate than solar in every country (relative to the land spread the ratio is 8 to 32 for wind against 56 to 87 for solar).
- On the logarithmic scale the interaction is zero to four decimals: the climate effect is proportional across the three land scenarios. Interaction on the absolute scale is below one percent of the variation (at most 0.9%, BRA wind) and arises from the scale of the effects, not from a different climate response of each land scenario.
- The countries differ: IND solar has the widest land interval (22.6 times), PRT wind the largest relative climate range after BRA wind.

## Limitations

- The decomposition describes this design. The land interval is bounded by two scenarios of the author and is not a probability distribution, and the climate side has 15 members that are not equally probable; the shares would change with other levels. They are not variance fractions of an uncertainty.
- It does not separate the climate effect on the resource from the effect on eligibility, because the land scenarios are applied to the same territorial layers for every member.
- It is gross technical potential (no network, demand, permitting or deployment limit) and the F5 window is 2041-2070.
- It uses one resolution (0.05 degrees, L-317) and the reference-member convention of F5.
- No causal decomposition, no confirmatory test and no p-value is given.

## Where it goes

Article A (planning folder, `02_POTENCIAL_CLIMA_VERSUS_TERRITORIO`) and the results chapter of the thesis on the potential (RO1). The question is in METHODOLOGY 12.3.0, Section 1.1 (DEC-163).
