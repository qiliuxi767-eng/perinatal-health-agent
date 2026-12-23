import importlib.util
import json
import stat
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch


PROJECT_ROOT = Path(__file__).resolve().parents[1]
EVALUATOR_PATH = PROJECT_ROOT / "evaluate_live.py"
SPEC = importlib.util.spec_from_file_location("live_evaluator", EVALUATOR_PATH)
evaluator = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(evaluator)


class TraceClient:
    def __init__(self):
        self.responses = self
        self.calls = 0

    def create(self, **kwargs):
        self.calls += 1
        if self.calls == 1:
            output = [
                SimpleNamespace(
                    type="function_call",
                    name="query_sql",
                    call_id="call_1",
                    arguments=json.dumps({
                        "sql": "SELECT COUNT(*) AS births FROM births",
                    }),
                )
            ]
        else:
            output = []
        return SimpleNamespace(
            status="completed",
            model="test-model",
            usage=SimpleNamespace(input_tokens=10, output_tokens=3),
            output=output,
        )


class LiveEvaluationTests(unittest.TestCase):
    def test_age_group_labels_include_40_plus(self):
        self.assertTrue(evaluator.group_ok("Maternal ages 40+", "40+"))
        self.assertTrue(evaluator.group_ok("40 or older", "40+"))

    def test_strict_row_match_requires_named_aggregate_columns(self):
        expected = {"births": 3510063}
        self.assertTrue(
            evaluator.strict_rows_match(
                ["births"],
                [[3510063]],
                expected,
            )
        )
        self.assertFalse(
            evaluator.strict_rows_match(
                ["unrelated_value"],
                [[3510063]],
                expected,
            )
        )
        self.assertTrue(
            evaluator.rows_match([[3510063]], expected)
        )

    def test_comparison_requires_both_groups_and_correct_maximum(self):
        expected = {
            "comparison": {
                "group_column": "age_group",
                "metric_column": "lbw_percentage",
                "higher_group": "20-24",
                "rows": [
                    {
                        "age_group": "20-24",
                        "total_births": 573517,
                        "lbw_births": 43280,
                        "lbw_percentage": 7.546,
                    },
                    {
                        "age_group": "25-29",
                        "total_births": 960666,
                        "lbw_births": 60581,
                        "lbw_percentage": 6.306,
                    },
                ],
            }
        }
        columns = [
            "age_group",
            "total_births",
            "lbw_births",
            "lbw_percentage",
        ]
        correct_rows = [
            ["20-24", 573517, 43280, 7.546],
            ["25-29", 960666, 60581, 6.306],
        ]
        wrong_rows = [
            ["20-24", 573517, 43280, 6.306],
            ["25-29", 960666, 60581, 7.546],
        ]
        self.assertTrue(
            evaluator.strict_rows_match(columns, correct_rows, expected)
        )
        self.assertFalse(
            evaluator.strict_rows_match(columns, wrong_rows, expected)
        )
        answer = (
            "For ages 20-24, there were 573,517 births and 43,280 low birth "
            "weight births (7.546%). For ages 25-29, there were 960,666 births "
            "and 60,581 low birth weight births (6.306%). The higher group "
            "was 20-24."
        )
        self.assertTrue(evaluator.strict_answer_match(answer, expected))

    def test_trace_records_sql_attempt_and_aggregate_output(self):
        trace = evaluator.Trace(TraceClient())
        first = trace.create(input=[])
        self.assertEqual(len(first.output), 1)

        output = {
            "ok": True,
            "columns": ["births"],
            "rows": [[3510063]],
            "suppressed_small_groups": 0,
        }
        trace.create(
            input=[
                {
                    "type": "function_call_output",
                    "call_id": "call_1",
                    "output": json.dumps(output),
                }
            ]
        )
        trace.finalize()

        self.assertEqual(trace.requests, 2)
        self.assertEqual(trace.input_tokens, 20)
        self.assertEqual(trace.output_tokens, 6)
        self.assertEqual(len(trace.sql_attempts), 1)
        attempt = trace.sql_attempts[0]
        self.assertEqual(attempt["execution_status"], "succeeded")
        self.assertEqual(
            attempt["aggregate_query_result"]["rows"],
            [[3510063]],
        )
        self.assertEqual(trace.tool_sequence[0]["status"], "succeeded")

    def test_report_sanitizes_private_paths_and_credential_shapes(self):
        private_path = "/example/private-data"
        secret = "mock-key-placeholder"
        with patch.dict(
            "os.environ",
            {
                "OPENAI_API_KEY": secret,
                "NATALITY_PARQUET_DIR": private_path,
            },
        ):
            sanitized = evaluator.sanitize_text(
                f"query failed at {private_path}; credential={secret}"
            )
            error = evaluator.sanitized_exception(
                SimpleNamespace(code=secret, status_code=401)
            )
        self.assertNotIn(secret, sanitized)
        self.assertNotIn(private_path, sanitized)
        self.assertIn("<redacted>", sanitized)
        self.assertNotIn(secret, json.dumps(error))

    def test_report_is_written_with_private_file_permissions(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            evaluator.save_report(
                Path(temporary_directory),
                "report.json",
                {"summary": {}, "cases": []},
            )
            report_path = Path(temporary_directory) / "report.json"
            self.assertEqual(
                stat.S_IMODE(report_path.stat().st_mode),
                0o600,
            )
            self.assertEqual(
                json.loads(report_path.read_text(encoding="utf-8")),
                {"summary": {}, "cases": []},
            )

    def test_summary_separates_sql_attempt_and_question_level_metrics(self):
        results = [
            {
                "sql_attempts": [
                    {"execution_status": "failed"},
                    {"execution_status": "succeeded"},
                ],
                "sql_execution_success": True,
                "sql_recovered_attempts": 1,
                "final_numerical_match": True,
                "strict_numeric_match": True,
                "legacy_numeric_screen_pass": True,
                "latency_seconds": 2.0,
                "number_of_tool_calls": 3,
                "number_of_api_requests": 2,
                "input_tokens": 20,
                "output_tokens": 10,
            },
            {
                "sql_attempts": [],
                "sql_execution_success": False,
                "sql_recovered_attempts": 0,
                "final_numerical_match": False,
                "strict_numeric_match": False,
                "legacy_numeric_screen_pass": False,
                "latency_seconds": 4.0,
                "number_of_tool_calls": 1,
                "number_of_api_requests": 1,
                "input_tokens": 10,
                "output_tokens": 5,
            },
        ]
        summary = evaluator.summarize(results, "benchmark", "test-model", 2)
        self.assertEqual(
            summary["sql_execution_success_rate_per_attempt"],
            0.5,
        )
        self.assertEqual(summary["question_level_sql_success_rate"], 0.5)
        self.assertEqual(summary["error_recovery_rate"], 1.0)
        self.assertEqual(summary["average_latency_seconds"], 3.0)
        self.assertEqual(summary["average_tool_calls"], 2.0)
        self.assertEqual(summary["total_api_requests"], 3)


if __name__ == "__main__":
    unittest.main()
