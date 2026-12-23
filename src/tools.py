from copy import deepcopy
import re

import sqlglot
from sqlglot import exp


_COLUMNS: tuple[dict[str, object], ...] = (
    {
        "name": "DPLURAL",
        "storage_type": "VARCHAR",
        "meaning": "Plurality recode",
        "valid_values": "1-4",
        "value_labels": {
            "1": "Single",
            "2": "Twin",
            "3": "Triplet",
            "4": "Quadruplet or higher",
        },
        "missing_values": "Blank means not reported where applicable.",
    },
    {
        "name": "MAGER",
        "storage_type": "TINYINT",
        "meaning": "Mother's age in single years",
        "valid_values": "12-50",
        "special_codes": {
            "12": "10-12 years",
            "50": "50 years or older",
        },
        "missing_values": "Blank means not reported where applicable.",
    },
    {
        "name": "DBWT",
        "storage_type": "SMALLINT",
        "meaning": "Birth weight in grams",
        "valid_values": "227-8165",
        "special_codes": {"9999": "Not stated"},
        "missing_values": "9999 means not stated; blank means not reported where applicable.",
    },
    {
        "name": "MRACEHISP",
        "storage_type": "VARCHAR",
        "meaning": "Mother's race and Hispanic origin recode",
        "valid_values": "1-7",
        "value_labels": {
            "1": "Non-Hispanic White only",
            "2": "Non-Hispanic Black only",
            "3": "Non-Hispanic AIAN only",
            "4": "Non-Hispanic Asian only",
            "5": "Non-Hispanic NHOPI only",
            "6": "Non-Hispanic more than one race",
            "7": "Hispanic",
        },
        "special_codes": {"8": "Origin unknown or not stated"},
        "missing_values": "8 means unknown/not stated; blank means not reported where applicable.",
    },
    {
        "name": "MEDUC",
        "storage_type": "VARCHAR",
        "meaning": "Mother's education",
        "valid_values": "1-8",
        "value_labels": {
            "1": "8th grade or less",
            "2": "9th through 12th grade, no diploma",
            "3": "High school graduate or GED",
            "4": "Some college, no degree",
            "5": "Associate degree",
            "6": "Bachelor's degree",
            "7": "Master's degree",
            "8": "Doctorate or professional degree",
        },
        "special_codes": {"9": "Unknown"},
        "missing_values": "9 means unknown; blank means not reported where applicable.",
    },
    {
        "name": "F_MEDUC",
        "storage_type": "VARCHAR",
        "meaning": "Reporting flag for mother's education",
        "value_labels": {"0": "Non-reporting", "1": "Reporting"},
        "missing_values": "Blank means not reported where applicable.",
    },
    {
        "name": "LBO_REC",
        "storage_type": "TINYINT",
        "meaning": "Live birth order recode",
        "valid_values": "1-8",
        "special_codes": {
            "8": "8 or more live births",
            "9": "Unknown or not stated",
        },
        "missing_values": "9 means unknown/not stated; blank means not reported where applicable.",
    },
    {
        "name": "SEX",
        "storage_type": "VARCHAR",
        "meaning": "Sex of infant",
        "value_labels": {"M": "Male", "F": "Female"},
        "missing_values": "Blank means not reported where applicable.",
    },
    {
        "name": "OEGest_Comb",
        "storage_type": "TINYINT",
        "meaning": "Obstetric estimate of gestation in weeks",
        "valid_values": "17-47",
        "special_codes": {"99": "Not stated"},
        "missing_values": "99 means not stated; blank means not reported where applicable.",
    },
)

_COHORTS: tuple[dict[str, object], ...] = (
    {
        "id": "C0",
        "name": "All live births",
        "inherits": None,
        "additional_criteria": [],
    },
    {
        "id": "C1",
        "name": "Singleton live births",
        "inherits": "C0",
        "additional_criteria": [
            {"column": "DPLURAL", "operator": "=", "value": "1"},
        ],
    },
    {
        "id": "C2",
        "name": "Primary descriptive low birth weight cohort",
        "inherits": "C1",
        "additional_criteria": [
            {
                "column": "MAGER",
                "operator": "between_inclusive",
                "values": [12, 50],
            },
            {
                "column": "DBWT",
                "operator": "between_inclusive",
                "values": [227, 8165],
            },
        ],
    },
    {
        "id": "C3",
        "name": "Complete-case regression cohort",
        "inherits": "C2",
        "additional_criteria": [
            {
                "column": "MRACEHISP",
                "operator": "between_inclusive",
                "values": [1, 7],
                "cast_to": "INTEGER",
            },
            {
                "column": "MEDUC",
                "operator": "between_inclusive",
                "values": [1, 8],
                "cast_to": "INTEGER",
            },
            {"column": "F_MEDUC", "operator": "=", "value": "1"},
            {
                "column": "LBO_REC",
                "operator": "between_inclusive",
                "values": [1, 8],
            },
            {"column": "SEX", "operator": "in", "values": ["M", "F"]},
        ],
    },
    {
        "id": "C4",
        "name": "Gestational-age sensitivity cohort",
        "inherits": "C3",
        "additional_criteria": [
            {
                "column": "OEGest_Comb",
                "operator": "between_inclusive",
                "values": [17, 47],
            },
        ],
    },
)


def describe_columns() -> dict[str, object]:
    return {
        "source": (
            "2025 NCHS Natality Public Use File User Guide: "
            "https://ftp.cdc.gov/pub/Health_Statistics/NCHS/"
            "Dataset_Documentation/DVS/natality/UserGuide2025.pdf"
        ),
        "columns": deepcopy(_COLUMNS),
        "cohorts": deepcopy(_COHORTS),
        "definitions": {
            "unit_of_analysis": "One live-birth record.",
            "low_birth_weight": {
                "column": "DBWT",
                "operator": "<",
                "threshold": 2500,
                "unit": "grams",
                "threshold_value_is_low_birth_weight": False,
                "missing_codes": ["9999"],
            },
            "maternal_age_groups": [
                {"label": "Under 20", "minimum": 12, "maximum": 19},
                {"label": "20-24", "minimum": 20, "maximum": 24},
                {"label": "25-29", "minimum": 25, "maximum": 29},
                {"label": "30-34", "minimum": 30, "maximum": 34},
                {"label": "35-39", "minimum": 35, "maximum": 39},
                {"label": "40+", "minimum": 40, "maximum": 50},
            ],
            "missing_value_guidance": (
                "For a missing-value question, retain the requested target "
                "population and count the missing code directly. Do not first "
                "apply valid-value filters to the variable being examined."
            ),
        },
    }


ALLOWED_SQL_COLUMNS = {
    "DPLURAL",
    "MAGER",
    "DBWT",
    "MRACEHISP",
    "MEDUC",
    "F_MEDUC",
    "LBO_REC",
    "SEX",
    "OEGEST_COMB",
}

ALLOWED_SQL_FUNCTIONS = {
    "AVG",
    "CASE",
    "CAST",
    "COALESCE",
    "COUNT",
    "IF",
    "ROUND",
    "SUM",
    "TRY_CAST",
}

MAX_RESULT_ROWS = 100
MINIMUM_GROUP_SIZE = 20
MAX_SQL_LENGTH = 4000


def _clean_error(message: str) -> str:
    message = re.sub(r"\s+", " ", message).strip()
    return message[:500]


def query_sql(
    connection,
    sql: str,
    max_rows: int = MAX_RESULT_ROWS,
    minimum_group_size: int = MINIMUM_GROUP_SIZE,
) -> dict[str, object]:
    if not isinstance(sql, str) or not sql.strip():
        return {"ok": False, "error": "SQL must be a non-empty string."}
    if len(sql) > MAX_SQL_LENGTH:
        return {"ok": False, "error": "SQL is too long."}
    if ";" in sql:
        return {"ok": False, "error": "Only one SQL statement is allowed."}

    max_rows = max(1, min(max_rows, MAX_RESULT_ROWS))
    minimum_group_size = max(1, minimum_group_size)

    try:
        parsed_statements = sqlglot.parse(sql, read="duckdb")
    except sqlglot.errors.ParseError as error:
        return {"ok": False, "error": f"SQL parse error: {_clean_error(str(error))}"}

    if len(parsed_statements) != 1 or not isinstance(parsed_statements[0], exp.Select):
        return {"ok": False, "error": "Only a single SELECT statement is allowed."}

    statement = parsed_statements[0]

    if statement.find(exp.With):
        return {"ok": False, "error": "WITH queries are not allowed."}
    if statement.find(exp.Subquery):
        return {"ok": False, "error": "Subqueries are not allowed."}
    if statement.find(exp.Join):
        return {"ok": False, "error": "JOIN queries are not allowed."}
    for projection in statement.expressions:
        if isinstance(projection.unalias(), exp.Star):
            return {
                "ok": False,
                "error": "SELECT * and wildcard expressions are not allowed.",
            }

    tables = {
        table.name.lower()
        for table in statement.find_all(exp.Table)
    }
    if tables != {"births"}:
        return {"ok": False, "error": "Only the births table is allowed."}

    select_aliases = {
        alias.alias.lower()
        for alias in statement.find_all(exp.Alias)
        if alias.alias
    }
    for column in statement.find_all(exp.Column):
        name = column.name.upper()
        if name not in ALLOWED_SQL_COLUMNS and column.name.lower() not in select_aliases:
            return {
                "ok": False,
                "error": f"Column '{column.name}' is not an allowed analytic column.",
            }

    aggregate_functions = list(statement.find_all(exp.AggFunc))
    if not aggregate_functions:
        return {
            "ok": False,
            "error": "The query must include an aggregate function.",
        }

    for function in statement.find_all(exp.Func):
        function_name = function.sql_name().upper()
        if function_name in {"AND", "OR", "NOT", "BETWEEN", "IN", "IS"}:
            continue
        if function_name not in ALLOWED_SQL_FUNCTIONS:
            return {
                "ok": False,
                "error": f"Function '{function_name}' is not allowed.",
            }

    group_expression = statement.args.get("group")
    grouped_columns = set()
    if group_expression is not None:
        grouped_columns = {
            column.name.lower()
            for column in group_expression.find_all(exp.Column)
        }
        grouped_columns.update(
            select_aliases
        )

    for projection in statement.expressions:
        projection_value = projection.unalias()
        if isinstance(projection_value, exp.Column):
            if projection_value.name.lower() not in grouped_columns:
                return {
                    "ok": False,
                    "error": "Individual columns cannot be returned without aggregation.",
                }

    statement.set("limit", exp.Limit(expression=exp.Literal.number(max_rows)))
    safe_sql = statement.sql(dialect="duckdb")

    try:
        cursor = connection.execute(safe_sql)
        column_names = [
            description[0]
            for description in cursor.description
        ]
        raw_rows = cursor.fetchall()
    except Exception as error:
        return {
            "ok": False,
            "error": f"DuckDB execution error: {_clean_error(str(error))}",
        }

    suppressed_rows = []
    has_group_by = statement.args.get("group") is not None
    count_column_names = {
        "n",
        "count",
        "births",
        "total_births",
        "lbw_births",
        "cases",
        "total",
    }

    for row in raw_rows:
        if has_group_by:
            should_suppress = False
            for column_name, value in zip(column_names, row):
                normalized_name = re.sub(r"[^a-z0-9]+", "_", column_name.lower())
                count_like = (
                    normalized_name in count_column_names
                    or normalized_name.startswith(("n_", "count_", "total_", "births_", "cases_"))
                )
                if count_like and isinstance(value, (int, float)):
                    if value < minimum_group_size:
                        should_suppress = True
                        break
            if should_suppress:
                continue
        suppressed_rows.append(list(row))

    return {
        "ok": True,
        "columns": column_names,
        "rows": suppressed_rows[:max_rows],
        "row_count": len(suppressed_rows[:max_rows]),
        "suppressed_small_groups": len(raw_rows) - len(suppressed_rows),
    }
