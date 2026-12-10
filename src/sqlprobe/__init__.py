"""sqlprobe: Text-to-SQL agent with ask-back clarifications and Spider/BIRD evaluation."""

from sqlprobe.models import (
    AgentTurn,
    AmbiguitySignal,
    AskBackResult,
    ColumnInfo,
    DatabaseSchema,
    Dialect,
    EvalItemOutcome,
    EvalSample,
    EvalSummary,
    ForeignKeyInfo,
    QueryResult,
    TableSchema,
    ValidationResult,
)
from sqlprobe.safety import normalize_sql, strip_sql_fences, validate_sql
from sqlprobe.schema import (
    detect_dialect,
    execute_readonly,
    format_result_table,
    introspect_schema,
)

__version__ = "0.1.0"

__all__ = [
    "__version__",
    "AgentTurn",
    "AmbiguitySignal",
    "AskBackResult",
    "ColumnInfo",
    "DatabaseSchema",
    "Dialect",
    "EvalItemOutcome",
    "EvalSample",
    "EvalSummary",
    "ForeignKeyInfo",
    "QueryResult",
    "TableSchema",
    "ValidationResult",
    "detect_dialect",
    "execute_readonly",
    "format_result_table",
    "introspect_schema",
    "normalize_sql",
    "strip_sql_fences",
    "validate_sql",
]
