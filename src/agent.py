import argparse
import json
import os
from pathlib import Path

from dotenv import load_dotenv
from openai import OpenAI

from database import connect_database
from tools import describe_columns, query_sql


MAX_TOOL_STEPS = 6

INSTRUCTIONS = """
You answer aggregate questions about 2025 NCHS Natality live-birth records.
Use query_sql for every data question. Before cohort-sensitive queries, use
describe_columns to identify the requested population and applicable codes.

Choose the cohort that matches the question:
- C0 is all rows in births; C1 adds only DPLURAL='1'.
- C2 inherits C1 and adds valid maternal age (12-50) and birth weight
  (227-8165). Use C2 for primary descriptive low birth weight prevalence.
- C3 inherits C2 and adds complete-case regression covariate criteria.
  Complete-case status does not require valid gestational age.
- C4 inherits C3 and adds valid gestational age (17-47).
Do not silently substitute C2, C3, or C4 for a question asking for C0 or C1.
Apply only filters needed for the question. A subgroup criterion is not a
reason to apply every criterion from a narrower cohort.

Low birth weight means DBWT < 2500 grams. Exactly 2500 grams is not low birth
weight. DBWT=9999 is not stated, not a measured weight. For missing-value
questions, retain the requested target population and count the missing code
directly; do not filter the target variable to its valid range first.
Use TRY_CAST when comparing numeric codes stored as strings.

Distinguish an absolute case count from prevalence. For prevalence, use the
eligible births with valid birth weight as the denominator, and report the
numerator and denominator when useful. Use the requested maternal age groups:
Under 20, 20-24, 25-29, 30-34, 35-39, and 40+.

Return only statistics computed from query_sql results. Never invent a number,
odds ratio, confidence interval, or other uncomputed result. Do not interpret
birth-record associations as causal. Describe limitations when the requested
quantity cannot be calculated from the allowed variables.

If SQL fails, use the cleaned tool error to correct the query. The tool loop is
bounded; do not repeat an unchanged failing query or claim an unverified result.
"""

TOOLS = [
    {
        "type": "function",
        "name": "describe_columns",
        "strict": True,
        "description": "Describe allowed NCHS variables and analytic cohort definitions.",
        "parameters": {
            "type": "object",
            "properties": {},
            "required": [],
            "additionalProperties": False,
        },
    },
    {
        "type": "function",
        "name": "query_sql",
        "strict": True,
        "description": "Execute a validated aggregate SQL query against the local births table.",
        "parameters": {
            "type": "object",
            "properties": {
                "sql": {
                    "type": "string",
                    "description": "A single aggregate SELECT query using only the births table.",
                },
            },
            "required": ["sql"],
            "additionalProperties": False,
        },
    },
]


class AgentError(RuntimeError):
    pass


def run_agent(
    question: str,
    client,
    connection,
    model: str,
    max_tool_steps: int = MAX_TOOL_STEPS,
):
    input_items = [{"role": "user", "content": question}]

    for step in range(max_tool_steps + 1):
        response = client.responses.create(
            model=model,
            instructions=INSTRUCTIONS,
            tools=TOOLS,
            input=input_items,
        )

        input_items += response.output
        function_calls = [
            item
            for item in response.output
            if item.type == "function_call"
        ]

        if not function_calls:
            return {
                "answer": response.output_text,
                "tool_steps": step,
                "stopped": False,
            }

        if step >= max_tool_steps:
            return {
                "answer": (
                    "Stopped after reaching the tool-call limit. "
                    "No unverified statistic was invented."
                ),
                "tool_steps": step,
                "stopped": True,
            }

        for function_call in function_calls:
            try:
                arguments = json.loads(function_call.arguments)
            except json.JSONDecodeError as error:
                tool_result = {
                    "ok": False,
                    "error": f"Invalid JSON arguments: {error.msg}",
                }
            else:
                if function_call.name == "describe_columns":
                    tool_result = describe_columns()
                elif function_call.name == "query_sql":
                    sql = arguments.get("sql")
                    if not isinstance(sql, str):
                        tool_result = {
                            "ok": False,
                            "error": "query_sql requires a string SQL argument.",
                        }
                    else:
                        tool_result = query_sql(connection, sql)
                else:
                    tool_result = {
                        "ok": False,
                        "error": f"Unknown tool: {function_call.name}",
                    }

            input_items.append(
                {
                    "type": "function_call_output",
                    "call_id": function_call.call_id,
                    "output": json.dumps(tool_result),
                }
            )

    raise AgentError("Agent loop exited unexpectedly.")


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Ask an aggregate question about 2025 NCHS Natality."
    )
    parser.add_argument(
        "--question",
        default="How many singleton live births were recorded in 2025?",
        help="Natural-language question to answer from local aggregate data.",
    )
    args = parser.parse_args()

    load_dotenv(".env")

    data_dir = os.environ.get("NATALITY_PARQUET_DIR")
    model = os.environ.get("OPENAI_MODEL", "gpt-6-luna")
    if not data_dir:
        raise AgentError("NATALITY_PARQUET_DIR is missing.")
    if not os.environ.get("OPENAI_API_KEY"):
        raise AgentError("OPENAI_API_KEY is missing.")

    connection = connect_database(Path(data_dir))
    try:
        client = OpenAI()
        result = run_agent(
            question=args.question,
            client=client,
            connection=connection,
            model=model,
        )
        print(result["answer"])
        return 0
    finally:
        connection.close()


if __name__ == "__main__":
    raise SystemExit(main())
