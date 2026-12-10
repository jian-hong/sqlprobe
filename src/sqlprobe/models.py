"""Pydantic data models for sqlprobe."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

Dialect = Literal["sqlite", "duckdb"]


class ColumnInfo(BaseModel):
    """Metadata for a single database column."""

    name: str
    data_type: str = "TEXT"
    nullable: bool = True
    primary_key: bool = False
    sample_values: list[str] = Field(default_factory=list)


class ForeignKeyInfo(BaseModel):
    """Foreign-key link from a local column to a referenced table column."""

    column: str
    ref_table: str
    ref_column: str


class TableSchema(BaseModel):
    """Introspected metadata for a database table."""

    name: str
    columns: list[ColumnInfo] = Field(default_factory=list)
    foreign_keys: list[ForeignKeyInfo] = Field(default_factory=list)
    row_count: int | None = None

    def column_names(self) -> list[str]:
        return [col.name for col in self.columns]


class DatabaseSchema(BaseModel):
    """Introspected schema for a SQLite or DuckDB database."""

    dialect: Dialect
    source: str
    tables: list[TableSchema] = Field(default_factory=list)

    def table_names(self) -> list[str]:
        return [table.name for table in self.tables]

    def get_table(self, name: str) -> TableSchema | None:
        target = name.lower()
        for table in self.tables:
            if table.name.lower() == target:
                return table
        return None

    def to_ddl_prompt(self, include_samples: bool = True) -> str:
        """Render schema as compact SQL DDL with optional sample values for LLM prompts."""
        blocks: list[str] = [f"-- Dialect: {self.dialect}"]
        for table in self.tables:
            col_lines: list[str] = []
            for col in table.columns:
                parts = [f"  {col.name} {col.data_type or 'TEXT'}"]
                if col.primary_key:
                    parts.append("PRIMARY KEY")
                elif not col.nullable:
                    parts.append("NOT NULL")
                line = " ".join(parts)
                if include_samples and col.sample_values:
                    samples = ", ".join(repr(v) for v in col.sample_values[:3])
                    line += f" -- e.g. {samples}"
                col_lines.append(line)
            for fk in table.foreign_keys:
                col_lines.append(
                    f"  FOREIGN KEY ({fk.column}) REFERENCES {fk.ref_table}({fk.ref_column})"
                )
            header = f"CREATE TABLE {table.name} ("
            if table.row_count is not None:
                header = f"-- rows: {table.row_count}\n" + header
            blocks.append(header + "\n" + ",\n".join(col_lines) + "\n);")
        return "\n\n".join(blocks)


AmbiguityKind = Literal[
    "vague_metric",
    "ambiguous_column",
    "vague_timeframe",
    "underspecified_target",
    "llm_flagged",
]


class AmbiguitySignal(BaseModel):
    """Single detected reason a natural-language question needs clarification."""

    kind: AmbiguityKind
    question: str
    candidates: list[str] = Field(default_factory=list)


class AskBackResult(BaseModel):
    """Outcome of ambiguity analysis prior to SQL generation."""

    is_ambiguous: bool
    signals: list[AmbiguitySignal] = Field(default_factory=list)
    questions: list[str] = Field(default_factory=list)


class ValidationResult(BaseModel):
    """Outcome of sqlglot parsing, safety verification, and table checking."""

    is_valid: bool
    is_safe: bool
    normalized_sql: str | None = None
    statement_type: str | None = None
    referenced_tables: list[str] = Field(default_factory=list)
    unknown_tables: list[str] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)


class QueryResult(BaseModel):
    """Tabular result from executing a validated SQL query."""

    columns: list[str] = Field(default_factory=list)
    rows: list[list[Any]] = Field(default_factory=list)
    row_count: int = 0


class AgentTurn(BaseModel):
    """Structured result of one `sqlprobe ask` turn."""

    status: Literal["needs_clarification", "ok", "refused", "error"]
    question: str
    clarification: str | None = None
    clarifying_questions: list[str] = Field(default_factory=list)
    sql: str | None = None
    validation: ValidationResult | None = None
    result: QueryResult | None = None
    error: str | None = None


class EvalSample(BaseModel):
    """Normalized benchmark item from Spider or BIRD."""

    sample_id: str
    dataset: str
    db_id: str
    db_path: str
    question: str
    gold_sql: str
    evidence: str | None = None
    difficulty: str | None = None


class EvalItemOutcome(BaseModel):
    """Evaluation outcome for a single benchmark question."""

    sample_id: str
    db_id: str
    question: str
    gold_sql: str
    pred_sql: str
    status: str
    valid_sql: bool
    exact_match: bool
    exec_match: bool
    asked_back: bool = False
    error: str = ""
    latency_ms: float = 0.0


class EvalSummary(BaseModel):
    """Aggregated evaluation metrics and per-question outcomes."""

    dataset: str
    total: int
    valid_sql_count: int
    exact_match_count: int
    exec_match_count: int
    ask_back_count: int = 0
    valid_sql_rate: float = 0.0
    exact_match_rate: float = 0.0
    exec_match_rate: float = 0.0
    outcomes: list[EvalItemOutcome] = Field(default_factory=list)
