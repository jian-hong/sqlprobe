"""Schema introspection and read-only query execution for SQLite and DuckDB."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any, cast

import duckdb

from sqlprobe.models import (
    ColumnInfo,
    DatabaseSchema,
    Dialect,
    ForeignKeyInfo,
    QueryResult,
    TableSchema,
)
from sqlprobe.safety import validate_sql

DbHandle = str | Path | sqlite3.Connection | duckdb.DuckDBPyConnection

_SQLITE_READONLY_ALLOWED = {
    sqlite3.SQLITE_SELECT,
    sqlite3.SQLITE_READ,
    sqlite3.SQLITE_FUNCTION,
    sqlite3.SQLITE_RECURSIVE,
}


def _quote_ident(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def _strip_uri_scheme(target: str) -> tuple[str, Dialect | None]:
    if target.startswith("duckdb:///"):
        return target[len("duckdb:///") :], "duckdb"
    if target.startswith("duckdb://"):
        return target[len("duckdb://") :], "duckdb"
    if target.startswith("sqlite:///"):
        return target[len("sqlite:///") :], "sqlite"
    if target.startswith("sqlite://"):
        return target[len("sqlite://") :], "sqlite"
    return target, None


def detect_dialect(db: DbHandle, dialect: Dialect | None = None) -> Dialect:
    """Infer whether a database target is SQLite or DuckDB."""
    if dialect in ("sqlite", "duckdb"):
        return dialect
    if dialect is not None:
        raise ValueError(f"Unsupported dialect: {dialect!r}")

    if isinstance(db, sqlite3.Connection):
        return "sqlite"
    if isinstance(db, duckdb.DuckDBPyConnection):
        return "duckdb"

    raw = str(db)
    cleaned, uri_dialect = _strip_uri_scheme(raw)
    if uri_dialect is not None:
        return uri_dialect
    if cleaned == ":memory:":
        return "sqlite"

    path = Path(cleaned)
    suffix = path.suffix.lower()
    if suffix in {".duckdb", ".ddb"}:
        return "duckdb"
    if suffix in {".sqlite", ".sqlite3"}:
        return "sqlite"

    if path.is_file() and path.stat().st_size >= 16:
        header = path.read_bytes()[:16]
        if header.startswith(b"SQLite format 3\x00"):
            return "sqlite"
        if header[8:12] == b"DUCK":
            return "duckdb"

    return "sqlite"


def _sqlite_readonly_authorizer(
    action_code: int,
    param1: str | None,
    param2: str | None,
    db_name: str | None,
    trigger_name: str | None,
) -> int:
    del param1, param2, db_name, trigger_name
    if action_code in _SQLITE_READONLY_ALLOWED:
        return sqlite3.SQLITE_OK
    return sqlite3.SQLITE_DENY


def _open_sqlite(db: str | Path, read_only: bool = True) -> sqlite3.Connection:
    cleaned, _ = _strip_uri_scheme(str(db))
    if cleaned == ":memory:":
        return sqlite3.connect(":memory:")
    path = Path(cleaned).expanduser().resolve()
    if not path.exists():
        raise FileNotFoundError(f"SQLite database file not found: {path}")
    if read_only:
        uri = f"{path.as_uri()}?mode=ro"
        return sqlite3.connect(uri, uri=True)
    return sqlite3.connect(str(path))


def _open_duckdb(db: str | Path, read_only: bool = True) -> duckdb.DuckDBPyConnection:
    cleaned, _ = _strip_uri_scheme(str(db))
    if cleaned == ":memory:":
        return duckdb.connect(":memory:")
    path = Path(cleaned).expanduser().resolve()
    if not path.exists():
        raise FileNotFoundError(f"DuckDB database file not found: {path}")
    return duckdb.connect(str(path), read_only=read_only)


def _format_sample(value: Any, max_len: int = 40) -> str:
    text = str(value)
    if len(text) > max_len:
        return text[: max_len - 3] + "..."
    return text


def _introspect_sqlite_conn(
    conn: sqlite3.Connection,
    source: str,
    sample_limit: int,
) -> DatabaseSchema:
    cur = conn.cursor()
    cur.execute(
        "SELECT name FROM sqlite_master "
        "WHERE type = 'table' AND name NOT LIKE 'sqlite_%' "
        "ORDER BY name"
    )
    table_names = [row[0] for row in cur.fetchall()]
    tables: list[TableSchema] = []

    for tbl in table_names:
        q_tbl = _quote_ident(tbl)
        cur.execute(f"PRAGMA table_info({q_tbl})")
        raw_cols = cur.fetchall()

        cur.execute(f"PRAGMA foreign_key_list({q_tbl})")
        raw_fks = cur.fetchall()
        fks = [
            ForeignKeyInfo(
                column=str(fk[3]),
                ref_table=str(fk[2]),
                ref_column=str(fk[4] or "id"),
            )
            for fk in raw_fks
        ]

        cur.execute(f"SELECT COUNT(*) FROM {q_tbl}")
        count_row = cur.fetchone()
        row_count = int(count_row[0]) if count_row is not None else 0

        columns: list[ColumnInfo] = []
        for col in raw_cols:
            col_name = str(col[1])
            col_type = str(col[2] or "TEXT").upper()
            notnull = bool(col[3])
            is_pk = int(col[5] or 0) > 0
            samples: list[str] = []
            if sample_limit > 0 and row_count > 0:
                q_col = _quote_ident(col_name)
                try:
                    cur.execute(
                        f"SELECT DISTINCT {q_col} FROM {q_tbl} WHERE {q_col} IS NOT NULL LIMIT ?",
                        (sample_limit,),
                    )
                    samples = [_format_sample(r[0]) for r in cur.fetchall()]
                except sqlite3.Error:
                    samples = []
            columns.append(
                ColumnInfo(
                    name=col_name,
                    data_type=col_type,
                    nullable=not (notnull or is_pk),
                    primary_key=is_pk,
                    sample_values=samples,
                )
            )

        tables.append(
            TableSchema(
                name=tbl,
                columns=columns,
                foreign_keys=fks,
                row_count=row_count,
            )
        )

    return DatabaseSchema(dialect="sqlite", source=source, tables=tables)


def _introspect_duckdb_conn(
    conn: duckdb.DuckDBPyConnection,
    source: str,
    sample_limit: int,
) -> DatabaseSchema:
    raw_tables = conn.execute(
        "SELECT table_name FROM information_schema.tables "
        "WHERE table_schema = 'main' AND table_type = 'BASE TABLE' "
        "ORDER BY table_name"
    ).fetchall()
    table_names = [str(r[0]) for r in raw_tables]

    pk_map: dict[str, set[str]] = {}
    fk_map: dict[str, list[ForeignKeyInfo]] = {}
    constraints = conn.execute(
        "SELECT table_name, constraint_type, constraint_column_names, "
        "referenced_table, referenced_column_names "
        "FROM duckdb_constraints() WHERE schema_name = 'main'"
    ).fetchall()
    for tbl_name, c_type, c_cols, ref_tbl, ref_cols in constraints:
        t_key = str(tbl_name)
        if c_type == "PRIMARY KEY" and c_cols:
            pk_map.setdefault(t_key, set()).update(str(c) for c in c_cols)
        elif c_type == "FOREIGN KEY" and c_cols and ref_tbl and ref_cols:
            for local_col, remote_col in zip(c_cols, ref_cols, strict=False):
                fk_map.setdefault(t_key, []).append(
                    ForeignKeyInfo(
                        column=str(local_col),
                        ref_table=str(ref_tbl),
                        ref_column=str(remote_col),
                    )
                )

    tables: list[TableSchema] = []
    for tbl in table_names:
        q_tbl = _quote_ident(tbl)
        count_row = conn.execute(f"SELECT COUNT(*) FROM {q_tbl}").fetchone()
        row_count = int(count_row[0]) if count_row is not None else 0

        col_rows = conn.execute(
            "SELECT column_name, data_type, is_nullable "
            "FROM information_schema.columns "
            "WHERE table_schema = 'main' AND table_name = ? "
            "ORDER BY ordinal_position",
            [tbl],
        ).fetchall()

        pks = pk_map.get(tbl, set())
        columns: list[ColumnInfo] = []
        for col_name_raw, dtype_raw, is_null_raw in col_rows:
            col_name = str(col_name_raw)
            is_pk = col_name in pks
            nullable = (str(is_null_raw).upper() == "YES") and not is_pk
            samples: list[str] = []
            if sample_limit > 0 and row_count > 0:
                q_col = _quote_ident(col_name)
                try:
                    sample_rows = conn.execute(
                        f"SELECT DISTINCT {q_col} FROM {q_tbl} "
                        f"WHERE {q_col} IS NOT NULL LIMIT {int(sample_limit)}"
                    ).fetchall()
                    samples = [_format_sample(r[0]) for r in sample_rows]
                except duckdb.Error:
                    samples = []
            columns.append(
                ColumnInfo(
                    name=col_name,
                    data_type=str(dtype_raw).upper(),
                    nullable=nullable,
                    primary_key=is_pk,
                    sample_values=samples,
                )
            )

        tables.append(
            TableSchema(
                name=tbl,
                columns=columns,
                foreign_keys=fk_map.get(tbl, []),
                row_count=row_count,
            )
        )

    return DatabaseSchema(dialect="duckdb", source=source, tables=tables)


def introspect_schema(
    db: DbHandle,
    dialect: Dialect | None = None,
    sample_limit: int = 3,
) -> DatabaseSchema:
    """Introspect tables, columns, primary/foreign keys, and sample values."""
    resolved_dialect = detect_dialect(db, dialect=dialect)

    if isinstance(db, sqlite3.Connection):
        return _introspect_sqlite_conn(db, source=":connection:", sample_limit=sample_limit)
    if isinstance(db, duckdb.DuckDBPyConnection):
        return _introspect_duckdb_conn(db, source=":connection:", sample_limit=sample_limit)

    source_str = str(db)
    if resolved_dialect == "sqlite":
        conn = _open_sqlite(db, read_only=True)
        try:
            return _introspect_sqlite_conn(conn, source=source_str, sample_limit=sample_limit)
        finally:
            conn.close()

    conn_duck = _open_duckdb(db, read_only=True)
    try:
        return _introspect_duckdb_conn(conn_duck, source=source_str, sample_limit=sample_limit)
    finally:
        conn_duck.close()


def execute_readonly(
    db: DbHandle,
    sql: str,
    dialect: Dialect | None = None,
    max_rows: int = 500,
) -> QueryResult:
    """Execute a read-only SQL query on SQLite or DuckDB and return tabular results."""
    resolved_dialect = detect_dialect(db, dialect=dialect)
    validation = validate_sql(sql, dialect=resolved_dialect, allow_unsafe=False)
    if not validation.is_valid or not validation.is_safe:
        detail = "; ".join(validation.errors) or "refused by read-only safety gate"
        raise ValueError(f"Unsafe or invalid SQL for read-only execution: {detail}")

    if resolved_dialect == "sqlite":
        owns_conn = not isinstance(db, sqlite3.Connection)
        if owns_conn:
            if not isinstance(db, (str, Path)):
                raise TypeError("SQLite path must be str or Path when not passing a Connection")
            conn = _open_sqlite(db, read_only=True)
        else:
            conn = cast(sqlite3.Connection, db)
        try:
            conn.set_authorizer(_sqlite_readonly_authorizer)
            cur = conn.cursor()
            cur.execute(sql)
            columns = [desc[0] for desc in (cur.description or [])]
            fetched = cur.fetchmany(max_rows)
            rows = [list(r) for r in fetched]
            return QueryResult(columns=columns, rows=rows, row_count=len(rows))
        finally:
            if owns_conn:
                conn.close()
            else:
                conn.set_authorizer(None)

    owns_duck = not isinstance(db, duckdb.DuckDBPyConnection)
    if owns_duck:
        if not isinstance(db, (str, Path)):
            raise TypeError("DuckDB path must be str or Path when not passing a Connection")
        conn_duck = _open_duckdb(db, read_only=True)
    else:
        conn_duck = cast(duckdb.DuckDBPyConnection, db)
    try:
        rel = conn_duck.execute(sql)
        columns = [desc[0] for desc in (rel.description or [])]
        fetched = rel.fetchmany(max_rows)
        rows = [list(r) for r in fetched]
        return QueryResult(columns=columns, rows=rows, row_count=len(rows))
    finally:
        if owns_duck:
            conn_duck.close()


def format_result_table(result: QueryResult, max_display_rows: int = 20) -> str:
    """Format a QueryResult as a clean ASCII table."""
    if not result.columns:
        return "(no columns returned)"

    shown_rows = result.rows[:max_display_rows]
    str_rows = [[("NULL" if v is None else str(v)) for v in row] for row in shown_rows]
    widths = [len(col) for col in result.columns]
    for row in str_rows:
        for idx, cell in enumerate(row):
            if idx < len(widths):
                widths[idx] = max(widths[idx], len(cell))

    sep = "+" + "+".join("-" * (w + 2) for w in widths) + "+"
    header_cells = [f" {col.ljust(widths[i])} " for i, col in enumerate(result.columns)]
    header = "|" + "|".join(header_cells) + "|"
    lines = [sep, header, sep]
    for row in str_rows:
        padded = [
            f" {row[i].ljust(widths[i])} " if i < len(row) else " " * (widths[i] + 2)
            for i in range(len(widths))
        ]
        lines.append("|" + "|".join(padded) + "|")
    lines.append(sep)
    if len(result.rows) > max_display_rows:
        lines.append(f"... ({len(result.rows) - max_display_rows} more rows omitted)")
    return "\n".join(lines)
