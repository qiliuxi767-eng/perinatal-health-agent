import json
import os
import sys
import unittest
import importlib.util
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from database import ALLOWED_COLUMNS, connect_database
from tools import describe_columns, query_sql


PARQUET_DIR = os.environ.get("NATALITY_PARQUET_DIR")


@unittest.skipUnless(PARQUET_DIR, "NATALITY_PARQUET_DIR is not set")
class DatabaseAndToolTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.connection = connect_database(PARQUET_DIR)

    @classmethod
    def tearDownClass(cls):
        cls.connection.close()

    def test_database_loads_restricted_in_memory_table(self):
        row_count = self.connection.execute(
            "SELECT COUNT(*) FROM births"
        ).fetchone()[0]
        column_names = [
            row[0]
            for row in self.connection.execute("DESCRIBE births").fetchall()
        ]

        self.assertEqual(row_count, 3619990)
        self.assertEqual(column_names, list(ALLOWED_COLUMNS))

    def test_external_file_read_is_disabled(self):
        with self.assertRaises(Exception) as context:
            self.connection.execute(
                "SELECT * FROM read_csv('/etc/hosts') LIMIT 1"
            ).fetchall()

        self.assertIn("Permission", str(context.exception))

    def test_describe_columns_definitions(self):
        metadata = describe_columns()
        columns = {
            column["name"]: column
            for column in metadata["columns"]
        }

        self.assertEqual(len(columns), 9)
        self.assertEqual(columns["DBWT"]["special_codes"]["9999"], "Not stated")
        self.assertEqual(columns["MAGER"]["special_codes"]["50"], "50 years or older")
        cohorts = {cohort["id"]: cohort for cohort in metadata["cohorts"]}
        self.assertEqual(cohorts["C0"]["inherits"], None)
        self.assertEqual(cohorts["C1"]["inherits"], "C0")
        self.assertEqual(
            cohorts["C1"]["additional_criteria"],
            [{"column": "DPLURAL", "operator": "=", "value": "1"}],
        )
        self.assertEqual(cohorts["C2"]["inherits"], "C1")
        self.assertEqual(cohorts["C3"]["inherits"], "C2")
        c3_rules = {
            rule["column"]: rule
            for rule in cohorts["C3"]["additional_criteria"]
        }
        self.assertEqual(c3_rules["MRACEHISP"]["cast_to"], "INTEGER")
        self.assertEqual(c3_rules["MEDUC"]["cast_to"], "INTEGER")
        self.assertEqual(cohorts["C4"]["inherits"], "C3")
        self.assertNotIn(
            "OEGest_Comb",
            {item["column"] for item in cohorts["C3"]["additional_criteria"]},
        )
        self.assertEqual(
            cohorts["C4"]["additional_criteria"][0]["values"],
            [17, 47],
        )
        self.assertEqual(
            metadata["definitions"]["low_birth_weight"]["threshold"],
            2500,
        )
        self.assertFalse(
            metadata["definitions"]["low_birth_weight"][
                "threshold_value_is_low_birth_weight"
            ]
        )
        self.assertEqual(
            [group["label"] for group in metadata["definitions"]["maternal_age_groups"]],
            ["Under 20", "20-24", "25-29", "30-34", "35-39", "40+"],
        )

        metadata["columns"][0]["meaning"] = "modified"
        metadata["cohorts"][0]["name"] = "modified"
        self.assertEqual(
            describe_columns()["columns"][0]["meaning"],
            "Plurality recode",
        )
        self.assertEqual(describe_columns()["cohorts"][0]["name"], "All live births")

    def test_singleton_count_matches_reference(self):
        result = query_sql(
            self.connection,
            "SELECT COUNT(*) AS births FROM births WHERE DPLURAL = '1'",
        )

        self.assertTrue(result["ok"])
        self.assertEqual(result["rows"], [[3510063]])

    def test_lbw_prevalence_matches_reference(self):
        result = query_sql(
            self.connection,
            """
            SELECT
              COUNT(*) AS total_births,
              COUNT(*) FILTER (
                WHERE TRY_CAST(DBWT AS INTEGER) < 2500
              ) AS lbw_births,
              ROUND(
                100.0 * AVG(
                  CASE
                    WHEN TRY_CAST(DBWT AS INTEGER) < 2500 THEN 1
                    ELSE 0
                  END
                ),
                3
              ) AS lbw_percentage
            FROM births
            WHERE DPLURAL = '1'
              AND TRY_CAST(MAGER AS INTEGER) BETWEEN 12 AND 50
              AND TRY_CAST(DBWT AS INTEGER) BETWEEN 227 AND 8165
            """,
        )

        self.assertTrue(result["ok"])
        self.assertEqual(
            result["rows"],
            [[3506671, 242848, 6.925]],
        )

    def test_age_prevalence_matches_reference(self):
        result = query_sql(
            self.connection,
            """
            SELECT
              CASE
                WHEN TRY_CAST(MAGER AS INTEGER) < 20 THEN 'Under 20'
                WHEN TRY_CAST(MAGER AS INTEGER) BETWEEN 20 AND 24 THEN '20-24'
                WHEN TRY_CAST(MAGER AS INTEGER) BETWEEN 25 AND 29 THEN '25-29'
                WHEN TRY_CAST(MAGER AS INTEGER) BETWEEN 30 AND 34 THEN '30-34'
                WHEN TRY_CAST(MAGER AS INTEGER) BETWEEN 35 AND 39 THEN '35-39'
                WHEN TRY_CAST(MAGER AS INTEGER) >= 40 THEN '40+'
              END AS age_group,
              COUNT(*) AS total_births,
              COUNT(*) FILTER (
                WHERE TRY_CAST(DBWT AS INTEGER) < 2500
              ) AS lbw_births,
              ROUND(
                100.0 * AVG(
                  CASE
                    WHEN TRY_CAST(DBWT AS INTEGER) < 2500 THEN 1
                    ELSE 0
                  END
                ),
                3
              ) AS lbw_percentage
            FROM births
            WHERE DPLURAL = '1'
              AND TRY_CAST(MAGER AS INTEGER) BETWEEN 12 AND 50
              AND TRY_CAST(DBWT AS INTEGER) BETWEEN 227 AND 8165
            GROUP BY age_group
            """,
        )

        expected = {
            "Under 20": [125377, 12896, 10.286],
            "20-24": [573517, 43280, 7.546],
            "25-29": [960666, 60581, 6.306],
            "30-34": [1078211, 67807, 6.289],
            "35-39": [619497, 44275, 7.147],
            "40+": [149403, 14009, 9.377],
        }

        self.assertTrue(result["ok"])
        actual = {
            row[0]: list(row[1:])
            for row in result["rows"]
        }
        self.assertEqual(actual, expected)

    def test_heldout_reference_sql_matches_expected(self):
        heldout_path = PROJECT_ROOT / "questions" / "heldout_cases.json"
        cases = json.loads(heldout_path.read_text(encoding="utf-8"))
        self.assertEqual(len(cases), 5)

        for case in cases:
            with self.subTest(case=case["id"]):
                result = query_sql(self.connection, case["sql"])
                self.assertTrue(result["ok"], result.get("error"))
                records = [
                    dict(zip(result["columns"], row))
                    for row in result["rows"]
                ]
                expected = case["expected"]
                if "comparison" in expected:
                    comparison = expected["comparison"]
                    self.assertEqual(
                        records,
                        comparison["rows"],
                    )
                else:
                    self.assertEqual(len(records), 1)
                    for field, value in expected.items():
                        self.assertEqual(records[0].get(field), value)

    def test_malicious_and_individual_queries_are_blocked(self):
        queries = [
            "SELECT * FROM births LIMIT 5",
            "SELECT DBWT FROM births LIMIT 5",
            "SELECT COUNT(*) FROM births JOIN births AS b ON 1 = 1",
            "DROP TABLE births",
            "SELECT COUNT(*) FROM births; SELECT COUNT(*) FROM births",
            "SELECT COUNT(*) AS n FROM births WHERE DOB_MM = 1",
            "SELECT MD5(DBWT) AS x FROM births",
            "SELECT COUNT(*) FROM read_csv('/etc/hosts')",
        ]

        for sql in queries:
            with self.subTest(sql=sql):
                result = query_sql(self.connection, sql)
                self.assertFalse(result["ok"])
                self.assertTrue(result["error"])

    def test_small_groups_are_suppressed(self):
        result = query_sql(
            self.connection,
            """
            SELECT MAGER, COUNT(*) AS n
            FROM births
            WHERE DPLURAL = '1' AND TRY_CAST(MAGER AS INTEGER) = 12
            GROUP BY MAGER
            """,
            minimum_group_size=50,
        )

        self.assertTrue(result["ok"])
        self.assertLessEqual(result["row_count"], 100)
        self.assertGreater(result["suppressed_small_groups"], 0)
        self.assertTrue(
            all(row[1] >= 20 for row in result["rows"])
        )

    def test_evaluation_script_metrics(self):
        evaluate_path = PROJECT_ROOT / "questions" / "evaluate.py"
        spec = importlib.util.spec_from_file_location(
            "perinatal_evaluate",
            evaluate_path,
        )
        evaluate_module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(evaluate_module)

        test_cases = [
            {
                "id": "singleton-live-births",
                "question": "How many singleton live births were recorded in 2025?",
                "sql": "SELECT COUNT(*) AS births FROM births WHERE DPLURAL = '1'",
                "expected": {"births": 3510063},
            }
        ]
        metrics = evaluate_module.evaluate(
            self.connection,
            test_cases,
        )

        self.assertEqual(metrics["sql_execution_success_rate"], 1.0)
        self.assertEqual(metrics["numeric_accuracy"], 1.0)
        self.assertEqual(metrics["error_recovery_success"], 1.0)


if __name__ == "__main__":
    unittest.main()
