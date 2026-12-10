"""Unit tests for schema-grounded ask-back ambiguity detection."""

from __future__ import annotations

from pathlib import Path

from sqlprobe.askback import detect_ambiguity
from sqlprobe.schema import introspect_schema


def test_vague_ranking_triggers_metric_clarification(toy_sqlite_db: Path) -> None:
    schema = introspect_schema(toy_sqlite_db)
    res = detect_ambiguity("Show top 3 customers", schema)
    assert res.is_ambiguous
    assert any(sig.kind == "vague_metric" for sig in res.signals)
    assert any("orders.total_amount" in q for q in res.questions)
    metric_text = " ".join(res.questions)
    assert "COUNT(orders)" not in metric_text
    assert "COUNT(*)" in metric_text


def test_clarification_resolves_vague_ranking(toy_sqlite_db: Path) -> None:
    schema = introspect_schema(toy_sqlite_db)
    res = detect_ambiguity(
        "Show top 3 customers",
        schema,
        clarification="Rank by sum of orders.total_amount",
    )
    assert not res.is_ambiguous
    assert res.questions == []


def test_vague_timeframe_triggers_date_clarification_until_bounded(toy_sqlite_db: Path) -> None:
    schema = introspect_schema(toy_sqlite_db)
    vague = detect_ambiguity("List recent orders", schema)
    assert vague.is_ambiguous
    assert any(sig.kind == "vague_timeframe" for sig in vague.signals)

    resolved = detect_ambiguity(
        "List recent orders",
        schema,
        clarification="Orders since 2026-02-01",
    )
    assert not resolved.is_ambiguous


def test_ambiguous_shared_column_across_tables(toy_sqlite_db: Path) -> None:
    schema = introspect_schema(toy_sqlite_db)
    # Both customers and orders have a `status` column
    res = detect_ambiguity("Count rows by status", schema)
    assert res.is_ambiguous
    assert any(sig.kind == "ambiguous_column" for sig in res.signals)


def test_underspecified_prompt_lists_available_tables(toy_sqlite_db: Path) -> None:
    schema = introspect_schema(toy_sqlite_db)
    res = detect_ambiguity("Give me an overview", schema)
    assert res.is_ambiguous
    assert any(sig.kind == "underspecified_target" for sig in res.signals)
    assert any("customers" in q and "orders" in q for q in res.questions)


def test_specific_questions_do_not_trigger_ask_back(toy_sqlite_db: Path) -> None:
    schema = introspect_schema(toy_sqlite_db)
    for clear_q in [
        "How many customers are from UK?",
        "What is the total_amount of orders since 2026-01-01?",
        "Show the most recent 2 orders",
    ]:
        res = detect_ambiguity(clear_q, schema)
        assert not res.is_ambiguous, f"Unexpected ask-back for: {clear_q}"
