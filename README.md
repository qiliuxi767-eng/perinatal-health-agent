# Perinatal Health Data Analysis Agent

## Overview

This project is a minimal agent for answering descriptive questions about 2025
NCHS Natality live-birth records. It uses:

- Python and DuckDB
- OpenAI Responses API Function Calling
- A custom, bounded Agent Loop
- SQLGlot and local execution guards
- Saved R/DuckDB reference answers from the existing BST260 project

The agent does not download or copy the Natality data. It reads the 12 existing
monthly Parquet partitions on the local machine and returns only aggregate
statistics.

Example questions:

- How many singleton live births were recorded in 2025?
- What was the prevalence of low birth weight among singleton births?
- Which maternal age group had the highest low birth weight prevalence?

## Architecture

```mermaid
flowchart LR
    U[User question] --> A[Agent Loop]
    A --> M[OpenAI Responses API]
    M -->|function_call| A
    A --> D[describe_columns]
    A --> Q[query_sql]
    D -->|variable and cohort metadata| M
    Q -->|validated aggregate JSON| M
    Q --> DB[Restricted in-memory DuckDB]
    DB --> P[Local Parquet partitions]
    M --> R[Final natural-language answer]
```

The model receives tool schemas and function outputs; it does not receive a
database connection or file-system path. The local Python loop dispatches
`describe_columns` and `query_sql`, then sends tool outputs back to the model.

No LangChain, LangGraph, RAG, fine-tuning, or multi-agent framework is used.

## Data and Analytic Cohort

The local dataset contains 3,619,990 2025 live-birth records in 12 monthly
Parquet partitions.

The primary descriptive low birth weight cohort is:

- Singleton birth: `DPLURAL = '1'`
- Usable maternal age: `MAGER` from 12 through 50
- Usable birth weight: `DBWT` from 227 through 8,165 grams
- Low birth weight: `DBWT < 2500` grams

The primary descriptive cohort contains 3,506,671 births. There are 242,848
low birth weight births, for a prevalence of 6.925%.

The complete-case regression cohort is narrower and requires:

- Race/Hispanic origin `MRACEHISP` from 1 through 7
- Education `MEDUC` from 1 through 8
- Education reporting flag `F_MEDUC = '1'`
- Live birth order `LBO_REC` from 1 through 8
- Infant sex `SEX = 'M'` or `SEX = 'F'`

This complete-case cohort is not used as the prevalence denominator.
Gestational-age sensitivity cohorts are also not mixed into prevalence
questions.

Age groups are:

- Under 20
- 20-24
- 25-29
- 30-34
- 35-39
- 40+

Reference cohort counts and results were checked against the existing
BST260 R scripts and aggregate CSV files.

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

The tests require the local Parquet directory. This command does not call
OpenAI:

```bash
NATALITY_PARQUET_DIR=/absolute/path/to/natality_2025_parquet \
.venv/bin/python -m unittest discover -s tests -v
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

## Agent Loop

`run_agent()` in `src/agent.py`:

1. Adds the user question to `input_items`.
2. Calls `client.responses.create(...)` with the Instructions and tool schemas.
3. Reads typed Items in `response.output`.
4. Executes at most six local function calls.
5. Appends `function_call_output` Items with the matching `call_id`.
6. Sends the updated input list back to the model.
7. Stops with a final answer or an explicit tool-call-limit message.

SQL execution errors are returned as short, cleaned text. The loop allows a
bounded number of remaining tool steps for retry, but it is not an infinite
Self-correction loop.

## Tool 1: describe_columns

`describe_columns()` returns metadata for nine allowed variables:

- `DPLURAL`
- `MAGER`
- `DBWT`
- `MRACEHISP`
- `MEDUC`
- `F_MEDUC`
- `LBO_REC`
- `SEX`
- `OEGest_Comb`

It includes actual Parquet storage types, valid ranges, special codes,
descriptive meanings, and the primary prevalence cohort definition.

This tool does not query records or return a file path.

## Tool 2: query_sql

`query_sql()` is a restricted local execution tool:

- Parses SQL with SQLGlot before DuckDB execution.
- Allows only one aggregate `SELECT`.
- Allows only the in-memory `births` table.
- Allows only the nine variable names.
- Rejects `SELECT *`, joins, subqueries, CTEs, DML/DDL, semicolon chains,
  individual-record output, unknown columns, and unknown functions.
- Replaces the SQL limit with a maximum of 100 rows.
- Suppresses grouped rows with count-like values below `k=20`.
- Returns cleaned errors that are suitable for bounded Agent retry.

DuckDB loads only the nine allowed columns into an in-memory table. The
external-access setting is disabled after loading, preventing SQL from reading
arbitrary local files or remote file sources.

## Data Privacy and Safety

This project is designed for local, aggregate-only analysis:

- Original individual records remain on the local filesystem.
- The model does not receive individual rows or file paths.
- The model cannot receive a DuckDB connection.
- The database table contains only nine permitted columns.
- External file access is disabled in DuckDB.
- SQL is checked structurally and executed in a read-only in-memory table.
- Output limits and grouped small-sample suppression are enforced locally.

These controls reduce accidental and malicious data access. They are not
differential privacy. Repeated overlapping queries could still reveal
information, and a threshold of 20 is an application-specific suppression
rule rather than a formal privacy guarantee.

## Evaluation

The offline evaluation script currently measures tool behavior against the
saved BST260 reference answers:

- Numeric Accuracy
- SQL Execution Success Rate
- Error Recovery Success

An actual run in this project produced:

| Metric | Result |
|---|---:|
| Numeric Accuracy | 1.0 |
| SQL Execution Success Rate | 1.0 |
| Error Recovery Success | 1.0 |

These numbers describe direct tool execution and prewritten reference SQL.
They do **not** measure real OpenAI model accuracy, natural-language answer
quality, or the model's ability to generate a retry SQL.

Ten test cases are in `questions/test_cases.json`. The saved run is in
`questions/evaluation_results.json`. The complete offline unit suite is
currently 11 tests.

## Limitations

- `gpt-6-luna` availability could not be confirmed with live API calls because
  the tested account reported no remaining API credits.
- Live model Function Calling is implemented but not included in a verified
  API evaluation.
- The SQL tool intentionally excludes CTEs, joins, subqueries, window
  functions, and most functions.
- The tool does not perform survey weighting; NCHS Natality is not NHANES.
- Observational associations are not interpreted as causal effects.
- The 20-row suppression threshold is not a complete privacy method.
- The project does not model confidence intervals or odds ratios unless those
  statistics are added and independently verified.

## Repository Structure

```text
perinatal-health-agent/
├── README.md
├── requirements.txt
├── .gitignore
├── .env.example
├── src/
│   ├── agent.py
│   ├── database.py
│   └── tools.py
├── tests/
│   ├── test_agent.py
│   └── test_tools.py
└── questions/
    ├── test_cases.json
    ├── evaluate.py
    └── evaluation_results.json
```

## Future Work

- Extend testing to 10-15 questions and add live model evaluation.
- Add real error-recovery trace logging.
- Add explicit denominator and missing-value self-checks.
- Improve SQL validation coverage without allowing arbitrary execution.
- Add a CLI or a small web interface only after the core loop is stable.
- Revisit Git author identity before the first public push.
