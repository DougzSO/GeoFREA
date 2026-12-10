# docs/thesis/hypotheses

Scientific documentation of the hypotheses H1 to H5 of v2, in LaTeX and in academic English. The statements of the hypotheses are in `docs/METHODOLOGY.md` (hypotheses of v2) and are never reformulated here.

Each hypothesis has its own pair of files:

| File | Content |
|---|---|
| `H<n>_methodology.tex` | motivation, statement and operational reading, definitions and equations, parameters, tests and validation, limitations, reproducibility |
| `H<n>_results_discussion.tex` | screening and validation results, the empirical results (placeholders until the official run), discussion, limitations |
| `hypothesis_template.tex` | the structure to copy for H2 to H5 (no content of any hypothesis) |

State of the files:

- H1: `H1_methodology.tex` and `H1_results_discussion.tex` written. H1 is exploratory and descriptive in v2: there is no confirmatory significance test and no p-value (M-F7-14, DEC-115, DEC-116, OQ-128 closed with scope limitation). The empirical section is a set of placeholders.
- H2: both files written from the code (rule of M-F7-14: top `ceil(0.20 N)` plants by `L_i`, exposure share at least 0.60, excess over capacity share at least 0.20, in 2/3 of the combinations); empirical section is a placeholder. Parameters are pre-registered only with `prereg-v2`.
- H3 to H5: files written from the template with the statements unchanged and explicit placeholders. They are methodologically pending and are not approved for pre-registration: H3 and H4 depend on the cost premium and the definition of low risk (OQ-134, OQ-135; the demand, planned-plant and fleet-year rules of M2 are decided, DEC-126 to DEC-129) and the selection rule (M-M3-03, OQ-122), and H5 on the same M2/M3 definitions. The rules are designed and approved in the M2 and M3 design commands; they must be closed before Session 7A (pre-registration) and do not block Session 3. The session that holds each design command is for the author to name; none is assumed here.

Rules:

1. The texts are written and revised from the implementation (`src/geofrea/`), the registered configuration (`config/`) and the evidence (`docs/evidence/`). An equation agrees with the code, and a number cites the file it comes from.
2. Methodology and results are kept in separate files so that the methodology can be reviewed and frozen before any result exists.
3. A result of the official run enters only after the annotated tag `prereg-v2` and the run; until then the section stays a placeholder. Screening on synthetic fields is labelled as screening and is never presented as an empirical result.
4. Statistical limitations are stated in the text, including that agreement of the 45 combinations is an ensemble-agreement rule and not 45 independent observations.
5. Only references that can be traced are cited; the full-text status of each reference is recorded as a comment next to its entry in `../references.bib`. No PDF is generated and `render_check` is not run for these files by the work that creates them.
6. The scientific content of a `.tex` file changes only with the author's authorization.
