"""From the project root: .venv/bin/python evaluate_live.py --live.
Without --live, run local preflight checks only. No reference SQL is sent to the model.
"""
import argparse
import json
import os
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "src"))

MAX_TOOL_STEPS = 4
MAX_OUTPUT_TOKENS = 1800
REQUEST_TIMEOUT_SECONDS = 60
MINIMUM_DATASET_ROWS = 3619990
RATE_TOLERANCE = 0.005501

_PATH_PATTERN = re.compile(
    r"(?<![A-Za-z0-9])(?:[A-Za-z]:[\\/]|/(?:[^\s,;:'\"()]+/)+)"
    r"[^\s,;:'\"()]*"
)


def sanitize_text(value):
    """Remove local paths and credential-shaped strings before writing reports."""
    text = str(value)
    for secret in (
        os.environ.get("OPENAI_API_KEY"),
        os.environ.get("NATALITY_PARQUET_DIR"),
        str(Path.home()),
    ):
        if secret:
            text = text.replace(secret, "<redacted>")
    text = re.sub(r"\bsk-[A-Za-z0-9_-]{8,}\b", "<redacted>", text)
    return _PATH_PATTERN.sub("<redacted-path>", text)


def sanitized_exception(exc):
    code = getattr(exc, "code", None)
    status_code = getattr(exc, "status_code", None)
    result = {"type": type(exc).__name__}
    if isinstance(status_code, int):
        result["status_code"] = status_code
    if isinstance(code, str):
        safe_code = sanitize_text(code)
        if re.fullmatch(r"[A-Za-z0-9_.-]{1,60}", safe_code):
            result["code"] = safe_code
    return result


def group_ok(text, group):
    normalized = re.sub(r"[–—−]", "-", str(text).lower())
    patterns = {
        "Under 20": r"(?:under|below|younger than|less than|<)\s*20\b|\b12\s*(?:-|to)\s*19\b",
        "20-24": r"\b20\s*(?:-|to)\s*24\b",
        "25-29": r"\b25\s*(?:-|to)\s*29\b",
        "30-34": r"\b30\s*(?:-|to)\s*34\b",
        "35-39": r"\b35\s*(?:-|to)\s*39\b",
        "40+": r"\b40\s*(?:\+|or older|and older|or more)(?!\w)",
    }
    pattern = patterns.get(str(group))
    return bool(pattern and re.search(pattern, normalized))


def rate_ok(value, target):
    return abs(value - target) <= RATE_TOLERANCE


def _formatted_answer(answer):
    return re.sub(r"(?<=\d),(?=\d{3}\b)", "", str(answer).replace("*", ""))


def answer_match(answer, expected):
    """Legacy V1 answer-only matcher, retained for like-for-like comparison."""
    text = _formatted_answer(answer)
    for field, value in expected.items():
        if field == "age_group":
            if not group_ok(text, value):
                return False
        elif field == "lbw_percentage":
            rates = re.findall(
                r"(?<![\d.\-])(\d+(?:\.\d+)?)\s*(?:%|percent\b)",
                text,
                re.I,
            )
            if not any(rate_ok(float(item), value) for item in rates):
                return False
        elif not re.search(
            rf"(?<![\d.\-]){re.escape(str(value))}(?:\.0+)?(?!\d|\.\d|\s*%)",
            text,
        ):
            return False
    return True


def rows_match(rows, expected):
    """Legacy V1 value-based row matcher, retained without semantic claims."""
    for row in rows:
        numbers = [item for item in row if type(item) in (int, float)]
        if "age_group" in expected and not any(
            group_ok(item, expected["age_group"]) for item in row
        ):
            continue
        if any(
            value not in numbers
            for field, value in expected.items()
            if field not in ("age_group", "lbw_percentage")
        ):
            continue
        if "lbw_percentage" in expected:
            target = expected["lbw_percentage"]
            if not any(
                rate_ok(item, target) or rate_ok(item * 100, target)
                for item in numbers
            ):
                continue
        if "age_group" in expected and len(rows) > 1:
            statistic = (
                "lbw_percentage"
                if "lbw_percentage" in expected
                else "lbw_births"
            )
            valid = False
            for index, item in enumerate(row):
                if type(item) not in (float, int):
                    continue
                if statistic == "lbw_percentage":
                    if not (
                        rate_ok(item, target)
                        or rate_ok(item * 100, target)
                    ):
                        continue
                elif item != expected[statistic]:
                    continue
                valid |= all(
                    other[index] is None
                    or (
                        type(other[index]) in (float, int)
                        and other[index] <= item
                    )
                    for other in rows
                )
            if not valid:
                continue
        return True
    return False


def strict_answer_match(answer, expected):
    """Check all requested labels and values; still requires SQL review."""
    text = _formatted_answer(answer)
    comparison = expected.get("comparison")
    if comparison:
        for expected_row in comparison["rows"]:
            for field, value in expected_row.items():
                if field == comparison["group_column"]:
                    if not group_ok(text, value):
                        return False
                elif field == comparison["metric_column"]:
                    rates = re.findall(
                        r"(?<![\d.\-])(\d+(?:\.\d+)?)\s*(?:%|percent\b)",
                        text,
                        re.I,
                    )
                    if not any(
                        rate_ok(float(item), value) for item in rates
                    ):
                        return False
                elif not _number_in_text(text, value):
                    return False
        return group_ok(text, comparison["higher_group"])

    for field, value in expected.items():
        if field == "subgroup":
            if str(value).lower() not in text.lower():
                return False
        elif field == "age_group":
            if not group_ok(text, value):
                return False
        elif field == "lbw_percentage":
            rates = re.findall(
                r"(?<![\d.\-])(\d+(?:\.\d+)?)\s*(?:%|percent\b)",
                text,
                re.I,
            )
            if not any(rate_ok(float(item), value) for item in rates):
                return False
        elif not _number_in_text(text, value):
            return False
    return True


def _number_in_text(text, value):
    return bool(
        re.search(
            rf"(?<![\d.\-]){re.escape(str(value))}(?:\.0+)?(?!\d|\.\d|\s*%)",
            text,
        )
    )


def strict_rows_match(columns, rows, expected):
    """Match expected fields to named result columns, not any coincident value."""
    records = [dict(zip(columns, row)) for row in rows]
    comparison = expected.get("comparison")
    if comparison:
        group_column = comparison["group_column"]
        metric_column = comparison["metric_column"]
        if group_column not in columns or metric_column not in columns:
            return False
        matched = []
        for expected_row in comparison["rows"]:
            label = expected_row[group_column]
            record = next(
                (item for item in records if item.get(group_column) == label),
                None,
            )
            if record is None:
                return False
            if any(record.get(field) != value for field, value in expected_row.items()):
                return False
            matched.append(record)
        if not matched:
            return False
        highest = max(matched, key=lambda item: item[metric_column])
        return highest[group_column] == comparison["higher_group"]

    group_field = "age_group" if "age_group" in expected else None
    if group_field and len(records) > 1:
        record = next(
            (
                item
                for item in records
                if item.get(group_field) == expected[group_field]
            ),
            None,
        )
        metric_field = (
            "lbw_percentage"
            if "lbw_percentage" in expected
            else "lbw_births"
        )
        if (
            record is None
            or metric_field not in columns
            or max(records, key=lambda item: item[metric_field]) is not record
        ):
            return False
    else:
        record = records[0] if records else None

    if record is None:
        return False
    return all(
        record.get(field) == value
        for field, value in expected.items()
        if field != "age_group"
    )


class Trace:
    """Collect tool inputs and aggregate outputs without changing the Agent Loop."""

    def __init__(self, client):
        self.client = client
        self.responses = self
        self.requests = 0
        self.input_tokens = 0
        self.output_tokens = 0
        self.actual_model = None
        self.calls = {}
        self.tool_sequence = []
        self.sql_attempts = []
        self._recorded_outputs = set()

    def create(self, **kwargs):
        self._capture_outputs(kwargs["input"])
        self.requests += 1
        response = self.client.responses.create(
            **kwargs,
            max_output_tokens=MAX_OUTPUT_TOKENS,
            store=False,
        )
        self.actual_model = getattr(response, "model", None)
        usage = getattr(response, "usage", None)
        if usage:
            self.input_tokens += getattr(usage, "input_tokens", 0) or 0
            self.output_tokens += getattr(usage, "output_tokens", 0) or 0
        if getattr(response, "status", "completed") != "completed":
            raise RuntimeError("Model response incomplete")

        for item in response.output:
            if getattr(item, "type", None) != "function_call":
                continue
            call_id = item.call_id
            name = item.name
            record = {
                "call_id": call_id,
                "tool": name,
                "status": "pending",
            }
            self.calls[call_id] = {
                "name": name,
                "arguments": item.arguments,
                "record": record,
            }
            self.tool_sequence.append(record)
        return response

    def _capture_outputs(self, input_items):
        for item in input_items:
            if (
                not isinstance(item, dict)
                or item.get("type") != "function_call_output"
            ):
                continue
            call_id = item.get("call_id")
            if call_id in self._recorded_outputs:
                continue
            self._recorded_outputs.add(call_id)
            call = self.calls.get(call_id)
            if call is None:
                continue
            try:
                output = json.loads(item["output"])
            except (KeyError, TypeError, json.JSONDecodeError):
                output = {"ok": False, "error": "Unparseable tool output."}

            ok = bool(output.get("ok", call["name"] == "describe_columns"))
            call["record"]["status"] = "succeeded" if ok else "failed"
            if call["name"] != "query_sql":
                continue

            try:
                arguments = json.loads(call["arguments"])
            except (TypeError, json.JSONDecodeError):
                arguments = {}
            sql = arguments.get("sql")
            attempt = {
                "call_id": call_id,
                "generated_sql": sanitize_text(sql) if isinstance(sql, str) else None,
                "execution_status": "succeeded" if ok else "failed",
                "sanitized_error": (
                    sanitize_text(output.get("error", "SQL query failed."))
                    if not ok
                    else None
                ),
                "aggregate_query_result": None,
            }
            if ok:
                attempt["aggregate_query_result"] = {
                    "columns": output.get("columns", []),
                    "rows": output.get("rows", []),
                    "suppressed_small_groups": output.get(
                        "suppressed_small_groups", 0
                    ),
                }
            call["record"]["sql_attempt_index"] = len(self.sql_attempts)
            self.sql_attempts.append(attempt)

    def finalize(self):
        for call_id, call in self.calls.items():
            record = call["record"]
            if record["status"] != "pending":
                continue
            record["status"] = "not_executed"
            if call["name"] != "query_sql":
                continue
            try:
                arguments = json.loads(call["arguments"])
            except (TypeError, json.JSONDecodeError):
                arguments = {}
            sql = arguments.get("sql")
            record["sql_attempt_index"] = len(self.sql_attempts)
            self.sql_attempts.append(
                {
                    "call_id": call_id,
                    "generated_sql": (
                        sanitize_text(sql) if isinstance(sql, str) else None
                    ),
                    "execution_status": "not_executed",
                    "sanitized_error": "Tool call was not executed.",
                    "aggregate_query_result": None,
                }
            )


def _legacy_pass(answer, attempts, expected, stopped, error):
    final_attempt = attempts[-1] if attempts else None
    rows = []
    if final_attempt and final_attempt.get("aggregate_query_result"):
        rows = final_attempt["aggregate_query_result"].get("rows", [])
    return bool(
        final_attempt
        and final_attempt["execution_status"] == "succeeded"
        and rows_match(rows, expected)
        and answer_match(answer, expected)
        and not stopped
        and not error
    )


def _strict_pass(answer, attempts, expected, stopped, error):
    final_attempt = attempts[-1] if attempts else None
    result = (
        final_attempt.get("aggregate_query_result")
        if final_attempt
        else None
    )
    if (
        not result
        or final_attempt["execution_status"] != "succeeded"
        or stopped
        or error
    ):
        return False, False, False
    answer_ok = strict_answer_match(answer, expected)
    rows_ok = strict_rows_match(
        result.get("columns", []),
        result.get("rows", []),
        expected,
    )
    return answer_ok and rows_ok, answer_ok, rows_ok


def evaluate(case, client, connection, model, run_agent, suite):
    trace = Trace(client)
    started = time.monotonic()
    result = {}
    error = None
    try:
        result = run_agent(
            case["question"],
            trace,
            connection,
            model,
            max_tool_steps=MAX_TOOL_STEPS,
        )
    except Exception as exc:
        error = sanitized_exception(exc)
    finally:
        trace.finalize()

    answer = sanitize_text(result.get("answer", ""))
    stopped = bool(result.get("stopped"))
    strict_match, strict_answer, strict_rows = _strict_pass(
        answer,
        trace.sql_attempts,
        case["expected"],
        stopped,
        error,
    )
    legacy_match = (
        _legacy_pass(
            answer,
            trace.sql_attempts,
            case["expected"],
            stopped,
            error,
        )
        if suite == "benchmark"
        else None
    )

    sql_failures = [
        index
        for index, attempt in enumerate(trace.sql_attempts)
        if attempt["execution_status"] == "failed"
    ]
    recovered_failures = sum(
        any(
            later["execution_status"] == "succeeded"
            for later in trace.sql_attempts[index + 1 :]
        )
        for index in sql_failures
    )
    last_sql = trace.sql_attempts[-1] if trace.sql_attempts else None
    legacy_answer = (
        answer_match(answer, case["expected"])
        if suite == "benchmark"
        else None
    )
    legacy_rows = False
    if suite == "benchmark" and last_sql:
        result_data = last_sql.get("aggregate_query_result") or {}
        legacy_rows = rows_match(
            result_data.get("rows", []),
            case["expected"],
        )

    return {
        "question_id": case["id"],
        "original_question": sanitize_text(case["question"]),
        "expected_answer": case["expected"],
        "generated_answer": answer,
        "model_name": trace.actual_model or model,
        "error": error,
        "stopped": stopped,
        "tool_call_sequence": trace.tool_sequence,
        "sql_attempts": trace.sql_attempts,
        "sql_execution_success": any(
            attempt["execution_status"] == "succeeded"
            for attempt in trace.sql_attempts
        ),
        "sql_failed_attempts": len(sql_failures),
        "sql_recovered_attempts": recovered_failures,
        "legacy_answer_match": legacy_answer,
        "legacy_aggregate_row_match": legacy_rows if suite == "benchmark" else None,
        "legacy_numeric_screen_pass": legacy_match,
        "strict_answer_match": strict_answer,
        "strict_aggregate_match": strict_rows,
        "strict_numeric_match": strict_match,
        "final_numerical_match": (
            legacy_match if suite == "benchmark" else strict_match
        ),
        "manual_review_required": True,
        "manual_review_reason": (
            "Numeric checks cannot establish that the generated SQL used the "
            "intended cohort or statistic. Review the SQL and interpretation."
        ),
        "number_of_tool_calls": len(trace.tool_sequence),
        "number_of_api_requests": trace.requests,
        "input_tokens": trace.input_tokens,
        "output_tokens": trace.output_tokens,
        "latency_seconds": round(time.monotonic() - started, 3),
    }


def summarize(results, suite, model, planned):
    attempts = [
        attempt
        for case in results
        for attempt in case["sql_attempts"]
    ]
    sql_successes = sum(
        attempt["execution_status"] == "succeeded" for attempt in attempts
    )
    failed_attempts = [
        attempt
        for attempt in attempts
        if attempt["execution_status"] == "failed"
    ]
    recovered = sum(case["sql_recovered_attempts"] for case in results)
    numerical_matches = sum(
        case["final_numerical_match"] is True for case in results
    )
    strict_matches = sum(
        case["strict_numeric_match"] is True for case in results
    )
    legacy_cases = [
        case
        for case in results
        if case["legacy_numeric_screen_pass"] is not None
    ]
    denominator = len(results)
    return {
        "suite": suite,
        "model_name": model,
        "planned_questions": planned,
        "attempted_questions": denominator,
        "numerical_match_rate": (
            numerical_matches / denominator if denominator else None
        ),
        "numerical_match_definition": (
            "Legacy V1 screen for benchmark; structured answer-and-row match "
            "for heldout. Neither verifies SQL semantics."
        ),
        "legacy_numeric_screen_rate": (
            sum(case["legacy_numeric_screen_pass"] is True for case in legacy_cases)
            / len(legacy_cases)
            if legacy_cases
            else None
        ),
        "strict_numeric_match_rate": (
            strict_matches / denominator if denominator else None
        ),
        "sql_execution_success_rate_per_attempt": (
            sql_successes / len(attempts) if attempts else None
        ),
        "question_level_sql_success_rate": (
            sum(case["sql_execution_success"] for case in results) / denominator
            if denominator
            else None
        ),
        "error_recovery_rate": (
            recovered / len(failed_attempts) if failed_attempts else None
        ),
        "failed_sql_attempts": len(failed_attempts),
        "recovered_sql_attempts": recovered,
        "average_latency_seconds": (
            round(
                sum(case["latency_seconds"] for case in results) / denominator,
                3,
            )
            if denominator
            else None
        ),
        "average_tool_calls": (
            round(
                sum(case["number_of_tool_calls"] for case in results) / denominator,
                3,
            )
            if denominator
            else None
        ),
        "total_tool_calls": sum(case["number_of_tool_calls"] for case in results),
        "total_api_requests": sum(
            case["number_of_api_requests"] for case in results
        ),
        "total_input_tokens": sum(case["input_tokens"] for case in results),
        "total_output_tokens": sum(case["output_tokens"] for case in results),
        "manual_review_required": True,
    }


def save_report(directory, filename, report):
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = directory / filename
    temporary_path = path.with_name(f".{path.name}.tmp")
    file_descriptor = os.open(
        temporary_path,
        os.O_WRONLY | os.O_CREAT | os.O_TRUNC,
        0o600,
    )
    with os.fdopen(file_descriptor, "w", encoding="utf-8") as output:
        json.dump(report, output, indent=2, ensure_ascii=False)
        output.write("\n")
    temporary_path.replace(path)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--live",
        action="store_true",
        help="Allow paid OpenAI API requests.",
    )
    parser.add_argument(
        "--suite",
        choices=("benchmark", "heldout"),
        default="benchmark",
        help="Run the original ten cases or the separate held-out set.",
    )
    parser.add_argument(
        "--limit",
        type=int,
        help="Run only the first N cases in the selected suite.",
    )
    args = parser.parse_args()

    from dotenv import load_dotenv

    load_dotenv(ROOT / ".env")
    data_dir = os.environ.get("NATALITY_PARQUET_DIR")
    if not data_dir or not os.environ.get("OPENAI_API_KEY"):
        sys.exit("Check .env for NATALITY_PARQUET_DIR and OPENAI_API_KEY.")

    case_file = (
        "test_cases.json"
        if args.suite == "benchmark"
        else "heldout_cases.json"
    )
    cases = json.loads(
        (ROOT / "questions" / case_file).read_text(encoding="utf-8")
    )
    if args.limit is not None:
        if args.limit < 1 or args.limit > len(cases):
            parser.error(f"--limit must be between 1 and {len(cases)} for this suite.")
        cases = cases[: args.limit]

    from agent import OpenAI, run_agent
    from database import connect_database

    connection = connect_database(Path(data_dir))
    try:
        row_count = connection.execute(
            "SELECT count(*) FROM births"
        ).fetchone()[0]
        if row_count != MINIMUM_DATASET_ROWS:
            sys.exit("Unexpected cohort size. Check the 2025 data folder. No API calls made.")
        print(
            f"Local preflight passed for {args.suite}: {len(cases)} questions. "
            f"At most {len(cases) * (MAX_TOOL_STEPS + 1)} API requests; "
            "SDK retries disabled."
        )
        if not args.live:
            print("No API calls made. Add --live to run the paid evaluation.")
            return

        model = os.environ.get("OPENAI_MODEL", "gpt-6-luna")
        timestamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S_%f")
        filename = f"live_{args.suite}_{timestamp}.json"
        report_directory = Path.home() / "perinatal-evaluations"
        results = []
        run_error = None
        try:
            with OpenAI(
                timeout=REQUEST_TIMEOUT_SECONDS,
                max_retries=0,
            ) as client:
                for index, case in enumerate(cases, 1):
                    row = evaluate(
                        case,
                        client,
                        connection,
                        model,
                        run_agent,
                        args.suite,
                    )
                    results.append(row)
                    report = {
                        "created_at_utc": datetime.now(timezone.utc).isoformat(),
                        "summary": summarize(
                            results,
                            args.suite,
                            model,
                            len(cases),
                        ),
                        "cases": results,
                    }
                    save_report(report_directory, filename, report)
                    status = (
                        "ERROR"
                        if row["error"]
                        else "MATCH"
                        if row["final_numerical_match"]
                        else "REVIEW"
                    )
                    print(
                        f"{index}/{len(cases)} {row['question_id']} {status} "
                        f"{row['latency_seconds']}s",
                        flush=True,
                    )
                    if row["error"]:
                        break
        except Exception as exc:
            run_error = sanitized_exception(exc)

        report = {
            "created_at_utc": datetime.now(timezone.utc).isoformat(),
            "summary": summarize(results, args.suite, model, len(cases)),
            "run_error": run_error,
            "cases": results,
        }
        save_report(report_directory, filename, report)
        print(f"Report saved as ~/perinatal-evaluations/{filename}")
        if run_error:
            print(f"Stopped after {run_error['type']}; no raw error details logged.")
            sys.exit(1)
        if results and results[-1]["error"]:
            print("Stopped after API or Agent error; earlier cases are preserved.")
            sys.exit(1)
    finally:
        connection.close()


if __name__ == "__main__":
    main()
