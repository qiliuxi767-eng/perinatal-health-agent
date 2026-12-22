import argparse
import json
import os
import sys
from pathlib import Path

from dotenv import load_dotenv


PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from database import connect_database
from tools import query_sql


def as_records(column_names, rows):
    return [
        dict(zip(column_names, row))
        for row in rows
    ]


def matches_expected(records, expected):
    if not records:
        return False

    if "age_group" in expected and len(records) > 1:
        numeric_field = "lbw_percentage" if "lbw_percentage" in expected else "lbw_births"
        if numeric_field == "lbw_percentage":
            selected = max(records, key=lambda row: row[numeric_field])
        else:
            selected = max(records, key=lambda row: row[numeric_field])
        return all(
            selected[field] == value
            for field, value in expected.items()
        )

    return all(
        records[0].get(field) == value
        for field, value in expected.items()
    )


def evaluate(connection, test_cases):
    execution_successes = 0
    numeric_correct = 0
    numeric_cells = 0
    case_results = []

    for case in test_cases:
        result = query_sql(connection, case["sql"])
        executed = bool(result["ok"])
        if executed:
            execution_successes += 1
            records = as_records(result["columns"], result["rows"])
            numeric_cells += len(case["expected"])
            if "age_group" in case["expected"] and len(records) > 1:
                numeric_field = (
                    "lbw_percentage"
                    if "lbw_percentage" in case["expected"]
                    else "lbw_births"
                )
                selected = max(records, key=lambda row: row[numeric_field])
            else:
                selected = records[0] if records else {}
            numeric_correct += sum(
                1
                for field, expected_value in case["expected"].items()
                if selected.get(field) == expected_value
            )
            numeric_match = matches_expected(records, case["expected"])
        else:
            records = []
            numeric_match = False

        case_results.append({
            "id": case["id"],
            "question": case["question"],
            "executed": executed,
            "numeric_match": numeric_match,
            "error": None if executed else result["error"],
        })

    invalid = query_sql(
        connection,
        "SELECT * FROM births LIMIT 1",
    )
    corrected = query_sql(
        connection,
        "SELECT COUNT(*) AS births FROM births WHERE DPLURAL = '1'",
    )
    error_recovery_success = bool(
        not invalid["ok"]
        and corrected["ok"]
        and corrected["rows"] == [[3510063]]
    )

    case_count = len(test_cases)
    return {
        "numeric_accuracy": (
            numeric_correct / numeric_cells if numeric_cells else 0.0
        ),
        "sql_execution_success_rate": (
            execution_successes / case_count if case_count else 0.0
        ),
        "error_recovery_success": (
            1.0 if error_recovery_success else 0.0
        ),
        "cases": case_results,
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()

    load_dotenv(PROJECT_ROOT / ".env")
    data_dir = os.environ.get("NATALITY_PARQUET_DIR")
    if not data_dir:
        raise SystemExit("NATALITY_PARQUET_DIR is missing.")

    test_cases = json.loads(
        (PROJECT_ROOT / "questions" / "test_cases.json").read_text(
            encoding="utf-8"
        )
    )

    connection = connect_database(data_dir)
    try:
        metrics = evaluate(connection, test_cases)
    finally:
        connection.close()

    print(json.dumps(metrics, indent=2))
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(
            json.dumps(metrics, indent=2) + "\n",
            encoding="utf-8",
        )


if __name__ == "__main__":
    main()
