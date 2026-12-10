"""Unit tests for sqlglot SQL safety gate and query normalization."""

from __future__ import annotations

from pathlib import Path

import pytest

from sqlprobe.safety import normalize_sql, strip_sql_fences, validate_sql
from sqlprobe.schema import introspect_schema


def test_valid_select_and_cte_queries_pass(toy_sqlite_db: Path) -> None:
    schema = introspect_schema(toy_sqlite_db)
    simple = validate_sql("SELECT name, country FROM customers WHERE country = 'UK'", schema=schema)
    assert simple.is_valid
    assert simple.is_safe
    assert simple.referenced_tables == ["customers"]

    cte_sql = (
        "WITH spend AS ("
        "SELECT customer_id, SUM(total_amount) AS total FROM orders GROUP BY customer_id"
        ") SELECT c.name, s.total FROM customers c JOIN spend s ON c.id = s.customer_id"
    )
    cte_res = validate_sql(cte_sql, schema=schema)
    assert cte_res.is_valid
    assert cte_res.is_safe
    assert set(cte_res.referenced_tables) == {"orders", "customers"}


@pytest.mark.parametrize(
    "ddl_sql",
    [
        "DROP TABLE customers",
        "CREATE TABLE hacked (id INT)",
        "ALTER TABLE customers ADD COLUMN secret TEXT",
        "TRUNCATE TABLE orders",
    ],
)
def test_refuses_ddl_statements(ddl_sql: str) -> None:
    res = validate_sql(ddl_sql)
    assert not res.is_safe
    assert not res.is_valid


@pytest.mark.parametrize(
    "dml_sql",
    [
        "INSERT INTO customers VALUES (9, 'Mallory', 'US', 'active')",
        "UPDATE orders SET total_amount = 0",
        "DELETE FROM orders WHERE id = 101",
    ],
)
def test_refuses_dml_statements(dml_sql: str) -> None:
    res = validate_sql(dml_sql)
    assert not res.is_safe
    assert not res.is_valid


def test_refuses_multi_statement_injection() -> None:
    injected = "SELECT name FROM customers; DROP TABLE customers;"
    res = validate_sql(injected)
    assert not res.is_safe
    assert not res.is_valid
    assert res.statement_type == "MULTI_STATEMENT"


@pytest.mark.parametrize(
    ("unsafe_sql", "dialect"),
    [
        ("PRAGMA table_info(customers)", "sqlite"),
        ("ATTACH DATABASE 'other.db' AS other", "sqlite"),
        ("VACUUM", "sqlite"),
        ("COPY customers TO '/tmp/out.csv'", "duckdb"),
        ("SELECT * FROM read_csv_auto('/etc/passwd')", "duckdb"),
        ("SELECT * FROM read_parquet('s3://bucket/file.parquet')", "duckdb"),
    ],
)
def test_refuses_admin_and_duckdb_file_readers(unsafe_sql: str, dialect: str) -> None:
    res = validate_sql(unsafe_sql, dialect=dialect)  # type: ignore[arg-type]
    assert not res.is_safe
    assert not res.is_valid


def test_rejects_unknown_tables_against_schema(toy_sqlite_db: Path) -> None:
    schema = introspect_schema(toy_sqlite_db)
    res = validate_sql("SELECT * FROM nonexistent_ledger", schema=schema)
    assert res.is_safe
    assert not res.is_valid
    assert res.unknown_tables == ["nonexistent_ledger"]


def test_strips_markdown_code_fences() -> None:
    fenced = "```sql\nSELECT COUNT(*) FROM customers;\n```"
    assert strip_sql_fences(fenced) == "SELECT COUNT(*) FROM customers;"
    res = validate_sql(fenced)
    assert res.is_valid


def test_normalize_sql_canonicalizes_case_and_quotes() -> None:
    q1 = 'SELECT "Name", COUNT(*) FROM "Customers" GROUP BY "Name";'
    q2 = "select name, count(*) from customers group by name"
    assert normalize_sql(q1) == normalize_sql(q2)
