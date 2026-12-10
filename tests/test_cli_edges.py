"""CLI edge-case tests for coverage and UX."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from sqlprobe.cli import main as cli_main


def test_ask_requires_database(capsys: pytest.CaptureFixture[str]) -> None:
    rc = cli_main(["ask", "How many rows?"])
    assert rc == 2
    assert "required" in capsys.readouterr().err.lower()


def test_schema_json_output(toy_sqlite_db: Path, capsys: pytest.CaptureFixture[str]) -> None:
    rc = cli_main(["schema", "--db", str(toy_sqlite_db), "--json"])
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["dialect"] == "sqlite"
    assert "customers" in payload["tables"][0]["name"] or any(
        t["name"] == "customers" for t in payload["tables"]
    )


def test_ask_json_ok(toy_sqlite_db: Path, capsys: pytest.CaptureFixture[str]) -> None:
    rc = cli_main(
        [
            "ask",
            "--db",
            str(toy_sqlite_db),
            "--offline",
            "--json",
            "--clarify",
            "sum of orders.total_amount",
            "Show top 2 customers",
        ]
    )
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["status"] == "ok"


def test_eval_export_failures(
    toy_sqlite_db: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    samples = tmp_path / "dev.json"
    samples.write_text(
        json.dumps(
            [
                {
                    "db_id": "store",
                    "db_path": str(toy_sqlite_db),
                    "question": "How many customers?",
                    "query": "SELECT COUNT(*) FROM customers",
                }
            ]
        ),
        encoding="utf-8",
    )
    failures = tmp_path / "failures.jsonl"
    rc = cli_main(
        [
            "eval",
            "--dataset",
            "spider-dev",
            "--samples",
            str(samples),
            "--offline",
            "--out-dir",
            str(tmp_path / "reports"),
            "--export-failures",
            str(failures),
        ]
    )
    assert rc == 0
    assert "Failure export:" in capsys.readouterr().out
    assert failures.is_file()


def test_main_without_subcommand_exits_one() -> None:
    with pytest.raises(SystemExit) as exc:
        cli_main([])
    assert exc.value.code == 2
