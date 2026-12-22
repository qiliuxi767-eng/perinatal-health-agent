import json
import os
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace


PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from agent import run_agent
from database import connect_database


PARQUET_DIR = os.environ.get("NATALITY_PARQUET_DIR")


class FirstCallThenFinalClient:
    def __init__(self):
        self.responses = SimpleNamespace(create=self.create)
        self.call_count = 0
        self.last_input = None

    def create(self, **kwargs):
        self.call_count += 1
        self.last_input = kwargs["input"]
        if self.call_count == 1:
            function_call = SimpleNamespace(
                type="function_call",
                name="query_sql",
                call_id="call_1",
                arguments=json.dumps({
                    "sql": (
                        "SELECT COUNT(*) AS births "
                        "FROM births "
                        "WHERE DPLURAL = '1'"
                    ),
                }),
            )
            return SimpleNamespace(
                output=[function_call],
                output_text="",
            )
        return SimpleNamespace(
            output=[
                SimpleNamespace(
                    type="message",
                    role="assistant",
                )
            ],
            output_text="The 2025 singleton live-birth count is 3,510,063.",
        )


class AlwaysCallsToolClient:
    def __init__(self):
        self.responses = SimpleNamespace(create=self.create)
        self.call_count = 0

    def create(self, **kwargs):
        self.call_count += 1
        function_call = SimpleNamespace(
            type="function_call",
            name="query_sql",
            call_id=f"call_{self.call_count}",
            arguments=json.dumps({
                "sql": "SELECT COUNT(*) AS births FROM births",
            }),
        )
        return SimpleNamespace(
            output=[function_call],
            output_text="",
        )


@unittest.skipUnless(PARQUET_DIR, "NATALITY_PARQUET_DIR is not set")
class AgentLoopTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.connection = connect_database(PARQUET_DIR)

    @classmethod
    def tearDownClass(cls):
        cls.connection.close()

    def test_tool_output_is_appended_and_final_answer_returned(self):
        client = FirstCallThenFinalClient()

        result = run_agent(
            question="How many singleton live births were recorded in 2025?",
            client=client,
            connection=self.connection,
            model="fake-model",
        )

        self.assertFalse(result["stopped"])
        self.assertEqual(result["tool_steps"], 1)
        self.assertIn("3,510,063", result["answer"])
        tool_output_items = [
            item
            for item in client.last_input
            if isinstance(item, dict)
            and item.get("type") == "function_call_output"
        ]
        self.assertEqual(len(tool_output_items), 1)
        tool_output = json.loads(tool_output_items[0]["output"])
        self.assertTrue(tool_output["ok"])
        self.assertEqual(tool_output["rows"], [[3510063]])

    def test_tool_call_limit_stops_loop(self):
        client = AlwaysCallsToolClient()

        result = run_agent(
            question="Keep querying.",
            client=client,
            connection=self.connection,
            model="fake-model",
            max_tool_steps=6,
        )

        self.assertTrue(result["stopped"])
        self.assertEqual(result["tool_steps"], 6)
        self.assertEqual(client.call_count, 7)


if __name__ == "__main__":
    unittest.main()
