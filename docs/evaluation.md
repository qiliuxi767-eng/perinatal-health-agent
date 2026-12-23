# Evaluating the perinatal health agent

## What changed between runs?

We evaluated whether the agent could select the study population implied by a question.
Both versions used `gpt-6-luna`. The first run exposed three discrepancies on the
[ten original questions](../questions/test_cases.json). V2 added explicit cohort
inheritance to tool metadata and clarified population selection in the instructions.
Both changed together, so the experiment cannot isolate their individual effects.

| Question | V1 answer | V2 answer | Reference | Population |
|---|---:|---:|---:|---|
| Q2 · Singleton births | 3,506,671 | 3,510,063 | 3,510,063 | C1 |
| Q9 · Complete cases | 3,420,544 | 3,414,673 | 3,414,673 | C3 |
| Q10 · Gestational age sensitivity analysis | 3,505,020 | 3,413,512 | 3,413,512 | C4 |

The V1 answer to Q2 explicitly excluded births without valid age or weight.
Q9 mentioned gestational age even though C3 does not require it. V1 did not record
SQL, so the precise causes of the Q9 and Q10 discrepancies remain uncertain.
The successful V2 queries for all three apply the intended filters.

## Results from saved runs

| Metric | V1 benchmark | V2 benchmark | V2 held-out |
|---|---:|---:|---:|
| Legacy numerical match | 7/10 | 10/10 | — |
| V2 answer text screen | — | 10/10 | 5/5 |
| V2 strict composite | — | 2/10 | 0/5 |
| Successful SQL attempts | 10/11 | 10/12 | 6/6 |
| Questions with at least one successful query | 10/10 | 10/10 | 5/5 |
| Failed attempts followed by success | 1/1 | 2/2 | N/A |
| Mean seconds per question | 3.0643 | 3.4824 | 3.6022 |
| Tool calls | 21 | 21 | 11 |
| API requests | 31 | 31 | 15 |
| Input tokens | 28,694 | 48,687 | 24,340 |
| Output tokens | 2,227 | 2,156 | 1,383 |

[CSV summary](../results/evaluation_summary.csv) · [V1](../results/v1_benchmark.json) ·
[V2](../results/v2_benchmark.json) · [Held-out](../results/v2_heldout.json)

Each column represents one run. The benchmark was reused during development.
The [five additional questions](../questions/heldout_cases.json) probe subgroup selection,
missing education, exclusion counts, the 2,500 g boundary and age-specific prevalence.
They share the same dataset and some concepts with the benchmark. No V1 run exists
for this set. The small samples do not establish generalization to other datasets.

### Reading the scores

- The legacy screen looks for reference values in the answer and final SQL result.
  It accepts rounded percentages. It does not prove the query selected the intended records.
- The V2 answer screen looks for requested values and labels in the text. Their presence
  alone does not establish correct interpretation.
- The strict composite also requires a match against named fields in the final aggregate.
  Q1 returned `live_births` while the reference expects `births`. Both contained 3,619,990.
  Exact equality also rejects unrounded percentages against rounded references.
  A subgroup can be specified in a filter without appearing as a result column.
  All 13 strict failures failed the aggregate check. We retain the original scores.
- The JSON field `numerical_match_rate` uses the legacy screen for the benchmark
  and the strict composite for held-out cases. Do not compare those fields across suites.
  Blank CSV fields denote unavailable scores.

### A correct number with an incomplete denominator

In [V2 benchmark Q3](../results/v2_benchmark.json), two attempts failed validation
under the single-statement and function rules. Both preceded the same successful
query, so 2/2 recoveries represent one question. The agent reported 242,848 of
3,506,671 births (6.93%). The query omitted the C2 maternal-age condition and
applied the valid-weight range only to the denominator. A weight below 227 g
could therefore enter the numerator. The reference applies C2 to both counts.

The benchmark's input tokens rose by about 70% and mean latency by 14%.
Per-attempt SQL success fell from 90.9% to 83.3%. Only one run per version
is available, so timing and retry differences are descriptive.

### Report scope

The public reports retain questions, reference values, answers, tool order, recorded
failures and usage. V2 also includes generated SQL and aggregate outputs.
Run timestamps and tool call identifiers are omitted. V1 query text was never recorded.
No records from the underlying microdata are distributed.
