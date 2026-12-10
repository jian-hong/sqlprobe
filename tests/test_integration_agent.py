"""Integration tests with toy SQLite/DuckDB databases, mocked LLM HTTP, and CLI."""

from __future__ import annotations

import io
import json
from pathlib import Path

import httpx
import pytest

from sqlprobe.agent import SQLProbeAgent
from sqlprobe.cli import main as cli_main
from sqlprobe.llm import HeuristicOfflineBackend, OpenAICompatibleBackend


def _mock_openai_backend(responses: list[str]) -> OpenAICompatibleBackend:
    call_idx = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content.decode("utf-8"))
        assert payload["model"] == "mock-sql-model"
        idx = min(call_idx["n"], len(responses) - 1)
        call_idx["n"] += 1
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": responses[idx]}}]},
        )

    transport = httpx.MockTransport(handler)
    client = httpx.Client(transport=transport)
    return OpenAICompatibleBackend(
        api_key="test-placeholder",
        base_url="https://mock.local/v1",
        model="mock-sql-model",
        client=client,
    )


def test_agent_mocked_openai_ask_back_and_resolution_flow(toy_sqlite_db: Path) -> None:
    backend = _mock_openai_backend(
        [
            "CLARIFY: Should active records filter customers.status = 'active'?",
            "```sql\nSELECT name FROM customers WHERE status = 'active' ORDER BY name\n```",
        ]
    )
    agent = SQLProbeAgent(backend=backend, ask_back=True)

    # Specific enough to pass heuristic check, then LLM itself triggers CLARIFY
    first = agent.ask(toy_sqlite_db, "Show customer names filtered by active rule")
    assert first.status == "needs_clarification"
    assert "customers.status" in first.clarifying_questions[0]

    second = agent.ask(
        toy_sqlite_db,
        "Show customer names filtered by active rule",
        clarification="Yes, filter customers.status = 'active'",
    )
    assert second.status == "ok"
    assert second.result is not None
    assert second.result.rows == [["Ada Lovelace"], ["Grace Hopper"]]


def test_agent_mocked_llm_unsafe_sql_is_refused(toy_sqlite_db: Path) -> None:
    backend = _mock_openai_backend(["DELETE FROM orders WHERE total_amount < 100"])
    agent = SQLProbeAgent(backend=backend, ask_back=False)
    turn = agent.ask(toy_sqlite_db, "Remove small orders")
    assert turn.status == "refused"
    assert turn.validation is not None
    assert not turn.validation.is_safe


def test_agent_mocked_llm_hallucinated_table_is_rejected(toy_sqlite_db: Path) -> None:
    backend = _mock_openai_backend(["SELECT * FROM invoices"])
    agent = SQLProbeAgent(backend=backend, ask_back=False)
    turn = agent.ask(toy_sqlite_db, "List all invoices")
    assert turn.status == "error"
    assert turn.validation is not None
    assert turn.validation.unknown_tables == ["invoices"]


def test_agent_offline_join_and_aggregation_on_sqlite(toy_sqlite_db: Path) -> None:
    agent = SQLProbeAgent(backend=HeuristicOfflineBackend())
    ambiguous = agent.ask(toy_sqlite_db, "Show top 2 customers")
    assert ambiguous.status == "needs_clarification"

    resolved = agent.ask(
        toy_sqlite_db,
        "Show top 2 customers",
        clarification="by sum of total_amount",
    )
    assert resolved.status == "ok"
    assert resolved.result is not None
    assert resolved.result.rows == [["Grace Hopper", 520.0], ["Ada Lovelace", 425.0]]


def test_agent_duckdb_end_to_end_execution(toy_duckdb_db: Path) -> None:
    backend = _mock_openai_backend(
        [
            "SELECT d.dept_name, AVG(e.salary) AS avg_sal "
            "FROM departments d JOIN employees e ON d.id = e.dept_id "
            "GROUP BY d.dept_name ORDER BY avg_sal DESC"
        ]
    )
    agent = SQLProbeAgent(backend=backend, ask_back=False)
    turn = agent.ask(toy_duckdb_db, "Average salary by department")
    assert turn.status == "ok"
    assert turn.result is not None
    assert turn.result.rows == [["Research", 195000.0], ["Engineering", 180000.0]]


def test_agent_execute_false_skips_database_execution(toy_sqlite_db: Path) -> None:
    agent = SQLProbeAgent(backend=HeuristicOfflineBackend(), ask_back=False)
    turn = agent.ask(
        toy_sqlite_db,
        "How many customers are there?",
        execute=False,
    )
    assert turn.status == "ok"
    assert turn.sql is not None
    assert turn.result is None


def test_cli_ask_interactive_and_json_modes(
    toy_sqlite_db: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr("sys.stdin", io.StringIO("sum of orders.total_amount\n"))
    rc = cli_main(
        [
            "ask",
            "--db",
            str(toy_sqlite_db),
            "--offline",
            "--interactive",
            "Show top 2 customers",
        ]
    )
    assert rc == 0
    out = capsys.readouterr().out
    assert "Clarification needed" in out
    assert "Grace Hopper" in out

    rc_json = cli_main(
        [
            "ask",
            "--db",
            str(toy_sqlite_db),
            "--offline",
            "--json",
            "How many customers are from UK?",
        ]
    )
    assert rc_json == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["status"] == "ok"
    assert payload["result"]["rows"] == [[2]]
