# Edition selection on four archived ONS repairs

## Question and scope

Can a checker accept a service whose query path selects the wrong edition? These are post hoc controlled interventions on the four published-notice candidates in the November 25 matched study. The correctness of their outputs and the revision predictions were known before this protocol. The protocol fixes the interventions, question sets, reference identities and scoring rules before their first execution. The estimand is field and candidate detection for each of these interventions. Four notices remain four empirical episodes. The two introduced faults are constructed cases.

## Data and intervention

Take the saved graph-selective ReAM candidate (reader seed 11) from each notice. Its two editions previously passed exhaustive publisher scoring. The original policy, answers, reference commitments and input tree are authenticated by the pins in [inputs.json](inputs.json). Each candidate already stores a value for each field in both editions. Serve each request by the following version selection, holding its field identifier and underlying stored values fixed.

| Service behavior | Current request reads | Opening request reads |
|---|---|---|
| Correct route | Current | Opening |
| Revision never active | Opening | Opening |
| Historical request goes to current | Current | Current |

These cases exercise the query path over the saved answer records. They do not inject new writes, modify a checkpoint or rerun a learning algorithm. A saved reference keeps the requested edition even when the service selects a different one. Use the original exhaustive, committed same-backend replay and independent integer results for this specific candidate, separately for each reference. Their field IDs, ticks, scope and candidate bindings must agree with the original commitments. The first element of each archived measured pair is the original candidate tick and the second is the reference tick. Check those recorded candidate ticks against the candidate's own saved numerical values. Preserve both references, including any disagreement.

## Questions and outcomes

Use five scopes, each applied to the same candidate and both references. The first two lists are the original committed edited-current-quarters and edited-current-quarters-plus-affected-years lists. Restrict the original exhaustive list to all current annual fields for the years-only comparator, using the declared aggregate identifiers in the operands document. Use every current field for the fourth list. The fifth contains all opening and current fields. Paired opening/current inventories must match the declared quarters and years. The two scopes that happen to coincide on particular notices retain distinct labels.

For each of the 120 decisions (4 notices × 3 service behaviors × 5 question sets × 2 references), inspect every requested field. Use the original publication-tick rounding of numerical service reads (nearest, half away from zero). Any discrepancy rejects the candidate. Missing answers or references cause abstention if there is no discrepancy. Keep question identities, routed values, each reference's expected ticks, the complete lists of mismatches and missing IDs, and the decision. Persist every service answer and all checker decisions with SHA-256 commitments before the worker opens any publisher file.

The scorer then reads the independently extracted publisher cells from the named opening or current edition in each request. It scores every promised field, including uninspected fields. A missing service answer for an available target counts as wrong. An unavailable publisher target remains unassessed. Report all wrong field IDs per service behavior, with edition and field type, the number inspected and flagged, wrong fields flagged and missed, correct fields falsely flagged, missing/unassessed fields, acceptance and false acceptance. The correct-route condition tests for false rejection. Keep the unit of analysis visible. No aggregate prevalence estimate or speed comparison follows from these controls.

## Predictions fixed before executing the intervention

These counts were derived from the earlier four releases. Wrong answers should be confined to current requests for the inactive revision and opening requests for redirected history. The respective numbers of quarterly and annual fields that changed between published editions are:

| Notice | Quarterly | Annual | Expected wrong requests for each faulty route |
|---|---:|---:|---:|
| October 2019 | 4 | 1 | 5 |
| February 2017 | 130 | 0 | 130 |
| October 2024 | 3,224 | 811 | 4,035 |
| July 2025 | 1,922 | 0 | 1,922 |

In July 2025 the all-current-years comparator should accept an inactive revision that returns 1,922 wrong current quarters. In October 2024 all-current checking should accept redirected history while 4,035 historical answers are wrong. Every full two-edition check should reject both faults and accept the correct route if its reference agrees with all available publisher targets. Preserve differences from predictions as observed results rather than altering rules or omitting rows.

## Replication

The standard-library runner accepts `--root` for the verified input tree and `--out` for a new or empty output directory. The protocol, code, inputs and evidence files are physically copied and independently verified for each canonical run. One local CPU worker, 60 seconds per invocation, no training, model calls or network access. The two launches should reproduce the exact deterministic outputs. The first-stage `decisions.json` and `commit.json` precede publisher scoring. `score.json` preserves field-level truth and all scored decisions. `summary.csv` is one flat row per decision and `REVIEW.md` summarizes the current-years and historical-routing examples for the two references.
