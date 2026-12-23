# Perinatal Atlas

A Python agent that answers questions about **3,619,990 U.S. live births** in the
2025 NCHS Natality public-use file. It uses OpenAI function calling to look up
study definitions and query a local DuckDB table.

**Which births belong in the denominator?** There were 3,510,063 singleton births,
but only 3,506,671 met the age and weight criteria for the low birth weight analysis.
The first version used the narrower cohort even when asked for all singletons.

[Evaluation and failure analysis](docs/evaluation.md) · [Results CSV](results/evaluation_summary.csv) · [Run locally](#setup)

## Evaluation at a glance

| Recorded run | Legacy numerical match | V2 answer text screen | Strict composite | Successful SQL attempts |
|---|---:|---:|---:|---:|
| [V1 benchmark](results/v1_benchmark.json) | 7/10 | — | — | 10/11 |
| [V2 benchmark](results/v2_benchmark.json) | 10/10 | 10/10 | 2/10 | 10/12 |
| [V2 held-out](results/v2_heldout.json) | — | 5/5 | 0/5 | 6/6 |

V2 introduced five nested cohort definitions and revised instructions after reviewing
the baseline failures. All three discrepant counts matched on the second run.
The strict check also requires exact result fields and values, so SQL aliases
and rounding affect the score. Manual review found a separate issue in Q3:
the reported prevalence matched even though the SQL omitted a required age filter.
These small, single-run evaluations measure specific behaviors rather than overall accuracy.

## Local interface

Reference Mode lets you inspect ten saved examples and their reference SQL without
an API key or data download. Live Agent sends a new question to the model and
displays its answer, tool calls and aggregate results.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/dark.png">
  <img src="docs/screenshots/light.png" width="780" alt="Reference Mode showing 242,848 low birth weight cases among 3,506,671 eligible births">
</picture>

[View the expanded reference SQL](docs/screenshots/dark.png)

## How it works

```mermaid
flowchart TD
    A[Research question] --> B[Python agent loop]
    B --> C[OpenAI Responses API]
    C --> D{Next action}
    D -->|describe_columns| E[Cohort and variable definitions]
    E --> B
    D -->|query_sql| F[SQLGlot validation]
    F -->|Rejected| G[Error feedback]
    G --> B
    F -->|Accepted| H[Local DuckDB]
    H -->|Aggregate output| B
    D -->|Answer| I[Streamlit or CLI]
```

The [agent](src/agent.py) limits tool rounds and routes requests to two
[tools](src/tools.py). The evaluator passes only the question to the agent.
Reference SQL and expected values stay in the evaluation code.

## Data and cohorts

Prepare the [NCHS 2025 Natality data](https://www.cdc.gov/nchs/data_access/vitalstatsonline.htm)
as 12 monthly Parquet files in one directory. Use the column names below.
The [database loader](src/database.py) reads every `*.parquet` file directly in
that directory. Keep unrelated partitions outside it.

| Cohort | Additional criteria inherited by later cohorts | Births |
|---|---|---:|
| C0 | All live births | 3,619,990 |
| C1 | Singleton (`DPLURAL = 1`) | 3,510,063 |
| C2 | Maternal age (`MAGER`) 12–50 and birth weight (`DBWT`) 227–8,165 g | 3,506,671 |
| C3 | `MRACEHISP` 1–7, `MEDUC` 1–8, `F_MEDUC = 1`, `LBO_REC` 1–8 and `SEX` M or F | 3,414,673 |
| C4 | Obstetric gestational age (`OEGest_Comb`) 17–47 weeks | 3,413,512 |

Low birth weight means **under 2,500 g**. Exactly 2,500 g is excluded from the
case count. Weight code 9999 means not stated. C2 is the prevalence denominator,
C3 the complete-case regression cohort and C4 the sensitivity cohort.
Age groups are under 20, 20–24, 25–29, 30–34, 35–39 and 40+.

## Setup

### 1. Create the virtual environment

Python 3.12 is required. The project environment should not use the Apple
Command Line Tools Python 3.9 installation.

```bash
cd perinatal-health-agent
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
```

### Open Perinatal Atlas (optional)

After installing the dependencies, run this command from the project root.

```bash
.venv/bin/python -m streamlit run streamlit_app.py --server.address 127.0.0.1
```

**Reference Mode** displays ten saved results and their SQL from
`questions/test_cases.json`. It requires no API key or local birth records.
Switch to **Live Agent** to edit the selected question. **Run analysis** uses
API credits and requires the configuration in step 2. Questions, SQL and
aggregate tool outputs are sent to OpenAI. Do not enter personal information.
Live answers use Streamlit's Markdown renderer with unsafe HTML disabled.

### 2. Configure local environment variables

Copy the non-secret template:

```bash
cp .env.example .env
chmod 600 .env
```

Edit `.env`:

```dotenv
OPENAI_API_KEY=your_platform_issued_key
NATALITY_PARQUET_DIR=/absolute/path/to/natality_2025_parquet
```

Do not commit `.env` or paste the key into source, logs, or Git commands.
The key should come from an OpenAI Platform account with available API credits.

### 3. Run offline tests

Seven evaluator tests run without data. Ten more require the local Parquet directory. This command does not call
OpenAI:

```bash
.venv/bin/python -c \
  'from dotenv import load_dotenv; load_dotenv(".env"); import unittest; r=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.discover("tests")); raise SystemExit(not r.wasSuccessful())'
```

### 4. Run offline evaluation

```bash
NATALITY_PARQUET_DIR=/absolute/path/to/natality_2025_parquet \
.venv/bin/python questions/evaluate.py \
  --output questions/evaluation_results.json
```

### 5. Run the live Agent

The live run requires an API key with available credits and a model available
to the account:

```bash
.venv/bin/python src/agent.py \
  --question "What was the prevalence of low birth weight among singleton births?"
```

The model name defaults to `gpt-6-luna`. It can be overridden in `.env` with:

```dotenv
OPENAI_MODEL=an_available_responses_api_model
```

## Reproduce the live evaluation

The [benchmark](questions/test_cases.json) and [held-out questions](questions/heldout_cases.json)
are separate. The offline script above runs prewritten SQL. Live evaluation uses
model-generated queries and can produce different results on subsequent runs.

Preflight either suite without making API calls:

```bash
.venv/bin/python evaluate_live.py --suite benchmark
.venv/bin/python evaluate_live.py --suite heldout
```

After confirming model access and available credits, run the original
benchmark and held-out set as separate paid evaluations:

```bash
.venv/bin/python evaluate_live.py --live --suite benchmark
.venv/bin/python evaluate_live.py --live --suite heldout
```

Each completed question is saved immediately to a timestamped JSON report in
`~/perinatal-evaluations/`. The report records the original question,
expected/generated answer, actual model, every generated SQL attempt, tool
sequence, sanitized errors, aggregate query results, request/token counts, and
latency. Reports use owner-only file permissions. SDK retries are disabled;
a request failure stops the run, preserving completed cases.

## Data access and limitations

DuckDB loads nine columns locally and disables external access after loading.
SQLGlot checks query structure, tables, columns and functions. The tool caps results
at 100 rows and suppresses groups with recognized count fields below 20. These
heuristics do not guarantee privacy, especially across overlapping queries.
Live use sends prompts, generated SQL and tool outputs to OpenAI. Keep credentials
and individual records out of prompts and version control.

This research prototype supports descriptive analyses. Review the SQL and
cohort definitions before interpreting a result. The agent does not establish
causal effects or provide clinical decisions.
