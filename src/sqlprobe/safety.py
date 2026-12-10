"""SQL parsing, AST normalization, and read-only safety validation via sqlglot."""

from __future__ import annotations

import re
from typing import cast

import sqlglot
from sqlglot import exp
from sqlglot.errors import ParseError
from sqlglot.expressions import Expression

from sqlprobe.models import DatabaseSchema, Dialect, ValidationResult

_CODE_FENCE_RE = re.compile(r"^\s*```(?:sql)?\s*(.*?)\s*```\s*$", re.IGNORECASE | re.DOTALL)

_ALLOWED_ROOT_TYPES = (
    exp.Select,
    exp.Union,
    exp.Intersect,
    exp.Except,
    exp.Subquery,
)

_UNSAFE_NODE_TYPES = tuple(
    cls
    for name in (
        "Insert",
        "Update",
        "Delete",
        "Drop",
        "Create",
        "Alter",
        "Merge",
        "Command",
        "Pragma",
        "Copy",
        "LoadData",
        "Transaction",
        "Commit",
        "Rollback",
        "Set",
        "Grant",
        "Revoke",
        "Attach",
        "Detach",
        "TruncateTable",
        "Analyze",
        "Kill",
        "Use",
    )
    if (cls := getattr(exp, name, None)) is not None
)

_BLOCKED_TABLE_FUNCTIONS = {
    "read_csv",
    "read_csv_auto",
    "read_parquet",
    "read_json",
    "read_json_auto",
    "read_json_objects",
    "read_ndjson",
    "read_ndjson_auto",
    "read_blob",
    "read_text",
    "sqlite_scan",
    "postgres_scan",
    "mysql_scan",
    "iceberg_scan",
    "delta_scan",
    "glob",
}


def strip_sql_fences(raw_sql: str) -> str:
    """Extract raw SQL from optional Markdown code fences."""
    text = raw_sql.strip()
    match = _CODE_FENCE_RE.match(text)
    if match:
        text = match.group(1).strip()
    if text.upper().startswith("SQL:"):
        text = text[4:].strip()
    return text


def _extract_referenced_tables(statement: exp.Expression) -> list[str]:
    cte_names = {
        cte.alias_or_name.lower() for cte in statement.find_all(exp.CTE) if cte.alias_or_name
    }
    seen: list[str] = []
    seen_lower: set[str] = set()
    for tbl in statement.find_all(exp.Table):
        name = tbl.name
        if not name:
            continue
        low = name.lower()
        if low in cte_names or low in _BLOCKED_TABLE_FUNCTIONS:
            continue
        if low not in seen_lower:
            seen_lower.add(low)
            seen.append(name)
    return seen


def _find_blocked_functions(statement: exp.Expression) -> list[str]:
    blocked: list[str] = []
    for node in statement.walk():
        if isinstance(node, exp.Anonymous):
            fn_name = (node.name or "").lower()
            if fn_name in _BLOCKED_TABLE_FUNCTIONS:
                blocked.append(fn_name)
        elif isinstance(node, exp.Table):
            tbl_name = (node.name or "").lower()
            if tbl_name in _BLOCKED_TABLE_FUNCTIONS:
                blocked.append(tbl_name)
        elif isinstance(node, exp.Func):
            sql_name = node.sql_name().lower()
            raw_cls_name = type(node).__name__.lower()
            if sql_name in _BLOCKED_TABLE_FUNCTIONS or raw_cls_name in _BLOCKED_TABLE_FUNCTIONS:
                blocked.append(sql_name)
    return sorted(set(blocked))


def validate_sql(
    raw_sql: str,
    dialect: Dialect = "sqlite",
    schema: DatabaseSchema | None = None,
    allow_unsafe: bool = False,
    strict_schema: bool = True,
) -> ValidationResult:
    """Parse SQL with sqlglot, block DDL/DML/admin statements, and verify table names."""
    cleaned = strip_sql_fences(raw_sql)
    if not cleaned or not cleaned.strip("; \t\r\n"):
        return ValidationResult(
            is_valid=False,
            is_safe=True,
            errors=["Empty SQL query."],
        )

    try:
        parsed_list = [stmt for stmt in sqlglot.parse(cleaned, read=dialect) if stmt is not None]
    except ParseError as exc:
        return ValidationResult(
            is_valid=False,
            is_safe=True,
            errors=[f"SQL parse error: {exc}"],
        )

    if not parsed_list:
        return ValidationResult(
            is_valid=False,
            is_safe=True,
            errors=["Empty SQL statement after parsing."],
        )

    if len(parsed_list) > 1:
        return ValidationResult(
            is_valid=False,
            is_safe=False,
            statement_type="MULTI_STATEMENT",
            errors=[f"Multiple SQL statements ({len(parsed_list)}) are refused by safety gate."],
        )

    stmt = cast(Expression, parsed_list[0])
    stmt_type = stmt.key.upper()
    errors: list[str] = []
    is_safe = True

    if not allow_unsafe:
        if not isinstance(stmt, _ALLOWED_ROOT_TYPES):
            is_safe = False
            errors.append(
                f"Unsafe SQL statement type '{stmt_type}' is refused; "
                "only SELECT queries are allowed."
            )

        for node in stmt.walk():
            if isinstance(node, _UNSAFE_NODE_TYPES):
                is_safe = False
                node_type = node.key.upper()
                msg = f"Disallowed SQL operation '{node_type}' detected."
                if msg not in errors:
                    errors.append(msg)

        blocked_fns = _find_blocked_functions(stmt)
        if blocked_fns:
            is_safe = False
            errors.append(f"Blocked external file/scanner function(s): {', '.join(blocked_fns)}.")

    referenced_tables = _extract_referenced_tables(stmt)
    unknown_tables: list[str] = []
    if schema is not None:
        known = {t.lower() for t in schema.table_names()}
        unknown_tables = [t for t in referenced_tables if t.lower() not in known]
        if unknown_tables and strict_schema:
            errors.append(
                f"Query references unknown table(s) not in schema: {', '.join(unknown_tables)}."
            )

    normalized = stmt.sql(dialect=dialect)
    is_valid = is_safe and len(errors) == 0
    return ValidationResult(
        is_valid=is_valid,
        is_safe=is_safe,
        normalized_sql=normalized,
        statement_type=stmt_type,
        referenced_tables=referenced_tables,
        unknown_tables=unknown_tables,
        errors=errors,
    )


def _strip_identifier_quotes(node: exp.Expression) -> exp.Expression:
    if isinstance(node, exp.Identifier):
        return exp.Identifier(this=node.name.lower(), quoted=False)
    if isinstance(node, exp.Var):
        return exp.Var(this=node.name.lower())
    return node


def normalize_sql(sql: str, dialect: Dialect = "sqlite") -> str:
    """Canonicalize SQL into a normalized representation for Exact Match evaluation."""
    cleaned = strip_sql_fences(sql).strip().rstrip(";").strip()
    if not cleaned:
        return ""
    try:
        stmt = sqlglot.parse_one(cleaned, read=dialect)
    except ParseError:
        return " ".join(cleaned.lower().split())

    transformed = stmt.transform(_strip_identifier_quotes)
    rendered = transformed.sql(dialect=dialect, normalize=True, normalize_functions="lower")
    return " ".join(rendered.lower().split())
