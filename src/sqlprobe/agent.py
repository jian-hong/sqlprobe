"""Core Text-to-SQL agent combining schema introspection, ask-back, and sqlglot safety."""

from __future__ import annotations

from sqlprobe.askback import detect_ambiguity
from sqlprobe.llm import SQLGeneratorBackend, resolve_backend
from sqlprobe.models import AgentTurn, DatabaseSchema, Dialect
from sqlprobe.safety import validate_sql
from sqlprobe.schema import DbHandle, execute_readonly, introspect_schema


class SQLProbeAgent:
    """End-to-end Text-to-SQL agent with ask-back clarifications and read-only guardrails."""

    def __init__(
        self,
        backend: SQLGeneratorBackend | None = None,
        *,
        ask_back: bool = True,
        allow_unsafe: bool = False,
        strict_schema: bool = True,
    ) -> None:
        self.backend = backend or resolve_backend()
        self.ask_back = ask_back
        self.allow_unsafe = allow_unsafe
        self.strict_schema = strict_schema

    def ask(
        self,
        db: DbHandle,
        question: str,
        *,
        dialect: Dialect | None = None,
        schema: DatabaseSchema | None = None,
        clarification: str | None = None,
        evidence: str | None = None,
        execute: bool = True,
        max_rows: int = 500,
    ) -> AgentTurn:
        """Process a natural-language question against a SQLite or DuckDB database."""
        resolved_schema = schema or introspect_schema(db, dialect=dialect)

        if self.ask_back:
            ask_check = detect_ambiguity(
                question=question,
                schema=resolved_schema,
                clarification=clarification,
            )
            if ask_check.is_ambiguous:
                return AgentTurn(
                    status="needs_clarification",
                    question=question,
                    clarification=clarification,
                    clarifying_questions=ask_check.questions,
                )

        try:
            raw_output = self.backend.generate(
                schema=resolved_schema,
                question=question,
                clarification=clarification,
                evidence=evidence,
                allow_ask_back=self.ask_back and not clarification,
            )
        except Exception as exc:
            return AgentTurn(
                status="error",
                question=question,
                clarification=clarification,
                error=f"SQL generation failed: {exc}",
            )

        stripped = raw_output.strip()
        if self.ask_back and not clarification and stripped.upper().startswith("CLARIFY:"):
            llm_question = stripped.split(":", 1)[1].strip()
            if llm_question:
                return AgentTurn(
                    status="needs_clarification",
                    question=question,
                    clarifying_questions=[llm_question],
                )

        validation = validate_sql(
            raw_sql=stripped,
            dialect=resolved_schema.dialect,
            schema=resolved_schema,
            allow_unsafe=self.allow_unsafe,
            strict_schema=self.strict_schema,
        )

        if not validation.is_safe:
            return AgentTurn(
                status="refused",
                question=question,
                clarification=clarification,
                sql=stripped,
                validation=validation,
                error="; ".join(validation.errors),
            )

        if not validation.is_valid:
            return AgentTurn(
                status="error",
                question=question,
                clarification=clarification,
                sql=stripped,
                validation=validation,
                error="; ".join(validation.errors),
            )

        final_sql = validation.normalized_sql or stripped
        if not execute:
            return AgentTurn(
                status="ok",
                question=question,
                clarification=clarification,
                sql=final_sql,
                validation=validation,
            )

        try:
            query_result = execute_readonly(
                db=db,
                sql=final_sql,
                dialect=resolved_schema.dialect,
                max_rows=max_rows,
            )
        except Exception as exc:
            return AgentTurn(
                status="error",
                question=question,
                clarification=clarification,
                sql=final_sql,
                validation=validation,
                error=f"SQL execution error: {exc}",
            )

        return AgentTurn(
            status="ok",
            question=question,
            clarification=clarification,
            sql=final_sql,
            validation=validation,
            result=query_result,
        )
