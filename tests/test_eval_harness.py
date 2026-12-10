"""Unit and integration tests for Spider/BIRD evaluation harness and reports."""

from __future__ import annotations

import csv
import json
from pathlib import Path

import pytest

from sqlprobe.cli import main as cli_main
from sqlprobe.eval_harness import (
    compare_execution_results,
    is_exact_match,
    load_samples_from_json,
    run_evaluation,
    write_eval_reports,
)
from sqlprobe.models import DatabaseSchema


class _FixedMapBackend:
    def __init__(self, sql_by_question: dict[str, str]) -> None:
        self.sql_by_question = sql_by_question

    def generate(
        self,
        schema: DatabaseSchema,
        question: str,
        clarification: str | None = None,
        evidence: str | None = None,
        allow_ask_back: bool = False,
    ) -> str:
        del schema, clarification, evidence, allow_ask_back
        return self.sql_by_question.get(question, "SELECT 1")


def test_spider_and_bird_json_loaders(toy_sqlite_db: Path, tmp_path: Path) -> None:
    spider_json = tmp_path / "spider_samples.json"
    spider_json.write_text(
        json.dumps(
            [
                {
                    "db_id": "store",
                    "db_path": str(toy_sqlite_db),
                    "question": "How many customers are there?",
                    "query": "SELECT count(*) FROM customers",
                }
            ]
        ),
        encoding="utf-8",
    )
    spider_samples = load_samples_from_json(spider_json, dataset_name="spider-dev")
    assert len(spider_samples) == 1
    assert spider_samples[0].gold_sql == "SELECT count(*) FROM customers"

    bird_json = tmp_path / "bird_samples.json"
    bird_json.write_text(
        json.dumps(
            [
                {
                    "question_id": 42,
                    "db_id": "store",
                    "db_path": str(toy_sqlite_db),
                    "question": "How many active UK customers?",
                    "evidence": "active customers have status = 'active'",
                    "SQL": (
                        "SELECT COUNT(*) FROM customers "
                        "WHERE country = 'UK' AND status = 'active'"
                    ),
                    "difficulty": "simple",
                }
            ]
        ),
        encoding="utf-8",
    )
    bird_samples = load_samples_from_json(bird_json, dataset_name="bird-dev")
    assert len(bird_samples) == 1
    assert bird_samples[0].sample_id == "42"
    assert bird_samples[0].evidence == "active customers have status = 'active'"
    assert bird_samples[0].difficulty == "simple"


def test_execution_result_comparison_ordered_vs_unordered() -> None:
    rows_a = [["Ada", 10.0], ["Grace", 20]]
    rows_b = [["Grace", 20.0000001], ["Ada", 10]]
    assert compare_execution_results(rows_a, rows_b, ordered=False)
    assert not compare_execution_results(rows_a, rows_b, ordered=True)


def test_exact_match_handles_single_table_aliases() -> None:
    gold = "SELECT T1.name, T1.country FROM customers AS T1 WHERE T1.country = 'UK'"
    pred = "select name, country from customers where country = 'UK';"
    assert is_exact_match(gold, pred)


def test_run_evaluation_and_write_csv_markdown_reports(
    toy_sqlite_db: Path,
    tmp_path: Path,
) -> None:
    samples_json = tmp_path / "samples.json"
    samples_json.write_text(
        json.dumps(
            [
                {
                    "db_id": "store",
                    "db_path": str(toy_sqlite_db),
                    "question": "Count all customers",
                    "query": "SELECT COUNT(*) FROM customers",
                },
                {
                    "db_id": "store",
                    "db_path": str(toy_sqlite_db),
                    "question": "List UK customer names",
                    "query": "SELECT name FROM customers WHERE country = 'UK'",
                },
            ]
        ),
        encoding="utf-8",
    )
    samples = load_samples_from_json(samples_json, dataset_name="spider-mini")
    backend = _FixedMapBackend(
        {
            "Count all customers": "SELECT count(*) FROM customers",
            "List UK customer names": "SELECT name FROM customers WHERE country = 'US'",
        }
    )
    summary = run_evaluation(samples, backend=backend, dataset_name="spider-mini")
    assert summary.total == 2
    assert summary.valid_sql_count == 2
    assert summary.exact_match_count == 1
    assert summary.exec_match_count == 1

    out_dir = tmp_path / "out_reports"
    csv_file, md_file = write_eval_reports(summary, out_dir=out_dir, prefix="mini")
    assert csv_file.is_file()
    assert md_file.is_file()

    with csv_file.open("r", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    assert len(rows) == 2
    assert rows[0]["exec_match"] == "True"
    assert rows[1]["exec_match"] == "False"

    md_text = md_file.read_text(encoding="utf-8")
    assert "## Summary Metrics" in md_text
    assert "## Per-Question Outcomes" in md_text


def test_cli_eval_end_to_end_on_fixture(
    toy_sqlite_db: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    samples_json = tmp_path / "dev.json"
    samples_json.write_text(
        json.dumps(
            [
                {
                    "db_id": "store",
                    "db_path": str(toy_sqlite_db),
                    "question": "How many customers do we have?",
                    "query": "SELECT COUNT(*) FROM customers",
                }
            ]
        ),
        encoding="utf-8",
    )
    out_dir = tmp_path / "cli_reports"
    rc = cli_main(
        [
            "eval",
            "--dataset",
            "spider-dev",
            "--samples",
            str(samples_json),
            "--limit",
            "5",
            "--offline",
            "--out-dir",
            str(out_dir),
        ]
    )
    assert rc == 0
    stdout = capsys.readouterr().out
    assert "EX: 1/1 (100.0%)" in stdout
    assert (out_dir / "spider-dev_outcomes.csv").is_file()
    assert (out_dir / "spider-dev_report.md").is_file()


def test_downloaded_spider_fixture_slice_if_cached(tmp_path: Path) -> None:
    cache_dir = Path(".sqlprobe_cache/spider-dev")
    if not (cache_dir / "tables.json").is_file():
        pytest.skip("Spider cache not pre-downloaded in this environment")
    out_dir = tmp_path / "spider_ci_reports"
    rc = cli_main(
        [
            "eval",
            "--dataset",
            "spider-dev",
            "--data-dir",
            str(cache_dir),
            "--limit",
            "10",
            "--offline",
            "--out-dir",
            str(out_dir),
        ]
    )
    assert rc == 0
    assert (out_dir / "spider-dev_outcomes.csv").is_file()
