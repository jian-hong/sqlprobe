"""Unit tests for SQLite and DuckDB schema introspection and read-only execution."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from sqlprobe.models import QueryResult
from sqlprobe.schema import (
    detect_dialect,
    execute_readonly,
    format_result_table,
    introspect_schema,
)


def test_sqlite_introspection_tables_keys_and_samples(toy_sqlite_db: Path) -> None:
    schema = introspect_schema(toy_sqlite_db)
    assert schema.dialect == "sqlite"
    assert schema.table_names() == ["customers", "orders"]

    customers = schema.get_table("customers")
    assert customers is not None
    assert customers.row_count == 3
    pk_cols = [c.name for c in customers.columns if c.primary_key]
    assert pk_cols == ["id"]
    country_col = next(c for c in customers.columns if c.name == "country")
    assert set(country_col.sample_values) == {"UK", "US"}

    orders = schema.get_table("orders")
    assert orders is not None
    assert len(orders.foreign_keys) == 1
    assert orders.foreign_keys[0].column == "customer_id"
    assert orders.foreign_keys[0].ref_table == "customers"
    assert orders.foreign_keys[0].ref_column == "id"


def test_duckdb_introspection_tables_keys_and_samples(toy_duckdb_db: Path) -> None:
    schema = introspect_schema(toy_duckdb_db)
    assert schema.dialect == "duckdb"
    assert schema.table_names() == ["departments", "employees"]

    employees = schema.get_table("employees")
    assert employees is not None
    assert employees.row_count == 3
    pk_cols = [c.name for c in employees.columns if c.primary_key]
    assert pk_cols == ["id"]
    assert len(employees.foreign_keys) == 1
    assert employees.foreign_keys[0].ref_table == "departments"


def test_detect_dialect_magic_bytes_and_uris(
    toy_sqlite_db: Path,
    toy_duckdb_db: Path,
    tmp_path: Path,
) -> None:
    renamed_duck = tmp_path / "mystery.data"
    renamed_duck.write_bytes(toy_duckdb_db.read_bytes())
    assert detect_dialect(renamed_duck) == "duckdb"

    renamed_sqlite = tmp_path / "other.data"
    renamed_sqlite.write_bytes(toy_sqlite_db.read_bytes())
    assert detect_dialect(renamed_sqlite) == "sqlite"

    assert detect_dialect("duckdb:///tmp/test.db") == "duckdb"
    assert detect_dialect("sqlite:///tmp/test.duckdb") == "sqlite"


def test_to_ddl_prompt_renders_keys_and_samples(toy_sqlite_db: Path) -> None:
    schema = introspect_schema(toy_sqlite_db)
    ddl = schema.to_ddl_prompt(include_samples=True)
    assert "CREATE TABLE customers" in ddl
    assert "PRIMARY KEY" in ddl
    assert "FOREIGN KEY (customer_id) REFERENCES customers(id)" in ddl
    assert "Ada Lovelace" in ddl


def test_duckdb_writable_connection_blocks_mutation_via_sqlglot_gate(toy_duckdb_db: Path) -> None:
    import duckdb

    conn = duckdb.connect(str(toy_duckdb_db))
    try:
        with pytest.raises(ValueError, match="read-only"):
            execute_readonly(conn, "DROP TABLE departments")
    finally:
        conn.close()


def test_sqlite_readonly_authorizer_blocks_mutation(toy_sqlite_db: Path) -> None:
    conn = sqlite3.connect(str(toy_sqlite_db))
    try:
        with pytest.raises(ValueError, match="read-only"):
            execute_readonly(conn, "DELETE FROM orders WHERE id = 101")
    finally:
        conn.close()


def test_format_result_table_truncation_and_nulls() -> None:
    res = QueryResult(
        columns=["name", "score"],
        rows=[["Ada", 10], ["Grace", None], ["Alan", 8]],
        row_count=3,
    )
    rendered = format_result_table(res, max_display_rows=2)
    assert "NULL" in rendered
    assert "Ada" in rendered
    assert "1 more rows omitted" in rendered
