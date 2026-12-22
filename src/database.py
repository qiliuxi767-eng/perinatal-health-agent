from pathlib import Path

import duckdb


ALLOWED_COLUMNS = (
    "DPLURAL",
    "MAGER",
    "DBWT",
    "MRACEHISP",
    "MEDUC",
    "F_MEDUC",
    "LBO_REC",
    "SEX",
    "OEGest_Comb",
)


def connect_database(
    parquet_dir: str | Path,
) -> duckdb.DuckDBPyConnection:
    directory = Path(parquet_dir).expanduser().resolve(strict=True)
    if not directory.is_dir():
        raise NotADirectoryError(directory)

    parquet_files = sorted(directory.glob("*.parquet"))
    if not parquet_files:
        raise FileNotFoundError(f"No Parquet files found in {directory}")

    connection = duckdb.connect(":memory:")
    try:
        connection.read_parquet(
            [str(path) for path in parquet_files]
        ).select(*ALLOWED_COLUMNS).create("births")
        connection.execute("SET enable_external_access = false")
    except duckdb.Error:
        connection.close()
        raise

    return connection
