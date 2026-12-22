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
You analyze 2025 NCHS Natality aggregate data.
Use describe_columns before generating SQL if variable meanings or cohort definitions are unclear.
Use query_sql for all database questions.
For singleton prevalence, require DPLURAL='1', valid maternal age 12-50,
and valid birth weight 227-8165 unless the question clearly defines another cohort.
Low birth weight is DBWT < 2500 grams; DBWT=9999 is not stated and is excluded.
Return only results actually computed by the tool.
Do not report individual records, claim causation, or invent odds ratios or confidence intervals.
If SQL fails, inspect the cleaned error and try at most the remaining tool steps.
State that an association is observational and do not infer causal effects.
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
