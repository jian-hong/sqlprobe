"""Tests for demo database scripts, backlog issue sync, and documentation ASCII rules."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import create_demo_db  # type: ignore[import-not-found]  # noqa: E402
import sync_backlog_issues  # type: ignore[import-not-found]  # noqa: E402
from sqlprobe.schema import introspect_schema  # noqa: E402


def test_backlog_items_count_and_idempotent_sync(monkeypatch: pytest.MonkeyPatch) -> None:
    assert len(sync_backlog_issues.BACKLOG_ITEMS) == 15

    calls: list[tuple[str, str, dict[str, Any] | None]] = []

    def fake_request(
        method: str,
        url: str,
        token: str,
        payload: dict[str, Any] | None = None,
    ) -> Any:
        assert token == "fake-token"
        calls.append((method, url, payload))
        if method == "GET":
            return [{"title": sync_backlog_issues.BACKLOG_ITEMS[0]["title"]}]
        assert payload is not None
        assert payload["labels"] == ["enhancement"]
        idx = len(calls) - 1
        return {"html_url": f"https://github.com/jian-hong/sqlprobe/issues/{idx}"}

    monkeypatch.setattr(sync_backlog_issues, "_github_request", fake_request)
    urls = sync_backlog_issues.sync_issues("jian-hong/sqlprobe", token="fake-token")
    assert len(urls) == 14


def test_create_demo_db_script_builds_sqlite_and_duckdb(tmp_path: Path) -> None:
    sqlite_file = tmp_path / "demo_store.sqlite"
    duckdb_file = tmp_path / "demo_warehouse.duckdb"
    create_demo_db.build_sqlite_demo(sqlite_file)
    create_demo_db.build_duckdb_demo(duckdb_file)

    s_schema = introspect_schema(sqlite_file)
    assert s_schema.table_names() == ["customers", "orders"]

    d_schema = introspect_schema(duckdb_file)
    assert d_schema.table_names() == ["departments", "projects"]


def test_update_readme_benchmarks_is_idempotent(tmp_path: Path) -> None:
    import json

    import update_readme_benchmarks  # type: ignore[import-not-found]

    metrics = {
        "recorded_at_utc": "2026-01-01T00:00:00+00:00",
        "tests_collected": 9,
        "coverage_percent": 81.25,
        "environment": {"platform": "test-platform"},
        "spider_offline_eval": {
            "limit": 10,
            "valid_sql_rate": 1.0,
            "exact_match_rate": 0.1,
            "exec_match_rate": 0.2,
            "latency_ms": {"p50": 1.11},
        },
        "demo_ask_latency": {"latency_ms": {"p50": 2.22}},
    }
    readme = tmp_path / "README.md"
    metrics_path = tmp_path / "measurements.json"
    metrics_path.write_text(json.dumps(metrics), encoding="utf-8")
    readme.write_text(
        "\n".join(
            [
                "# demo",
                "",
                update_readme_benchmarks._TABLE_HEADER,
                "| --- | ---: | --- |",
                "| Pytest tests collected | 1 | `proof` |",
                "| Line coverage (`sqlprobe`) | 1% | `proof` |",
                "| Spider-dev offline Valid SQL | 1% (n=1) | `proof` |",
                "| Spider-dev offline Exact Match | 1% | same |",
                "| Spider-dev offline Execution Accuracy | 1% | same |",
                "| Demo ask p50 latency (offline) | 1 ms | `proof` |",
                "| Spider eval p50 per question (offline) | 1 ms | same |",
                "| Measurement date (UTC) | old | `proof` |",
                "| Runner note | old | `proof` |",
                "",
            ]
        ),
        encoding="utf-8",
    )
    original_readme = update_readme_benchmarks.README
    original_metrics = update_readme_benchmarks.METRICS
    try:
        update_readme_benchmarks.README = readme
        update_readme_benchmarks.METRICS = metrics_path
        assert update_readme_benchmarks.main() == 0
        first = readme.read_text(encoding="utf-8")
        assert "| Pytest tests collected | 9 |" in first
        assert update_readme_benchmarks.main() == 0
        second = readme.read_text(encoding="utf-8")
        assert second == first
    finally:
        update_readme_benchmarks.README = original_readme
        update_readme_benchmarks.METRICS = original_metrics


def test_update_readme_benchmarks_fails_when_row_missing(tmp_path: Path) -> None:
    import json

    import update_readme_benchmarks  # type: ignore[import-not-found]

    metrics_path = tmp_path / "measurements.json"
    metrics_path.write_text(
        json.dumps(
            {
                "recorded_at_utc": "2026-01-01T00:00:00+00:00",
                "tests_collected": 9,
                "coverage_percent": 81.25,
                "environment": {"platform": "test-platform"},
                "spider_offline_eval": {
                    "limit": 10,
                    "valid_sql_rate": 1.0,
                    "exact_match_rate": 0.1,
                    "exec_match_rate": 0.2,
                    "latency_ms": {"p50": 1.11},
                },
                "demo_ask_latency": {"latency_ms": {"p50": 2.22}},
            }
        ),
        encoding="utf-8",
    )
    readme = tmp_path / "README.md"
    readme.write_text(
        "\n".join(
            [
                update_readme_benchmarks._TABLE_HEADER,
                "| --- | ---: | --- |",
                "| Pytest tests collected | 1 | `proof` |",
                "",
            ]
        ),
        encoding="utf-8",
    )
    original_readme = update_readme_benchmarks.README
    original_metrics = update_readme_benchmarks.METRICS
    try:
        update_readme_benchmarks.README = readme
        update_readme_benchmarks.METRICS = metrics_path
        assert update_readme_benchmarks.main() == 1
    finally:
        update_readme_benchmarks.README = original_readme
        update_readme_benchmarks.METRICS = original_metrics


def test_docs_contain_no_em_or_en_dashes() -> None:
    repo_root = Path(__file__).resolve().parents[1]
    doc_files = [
        repo_root / "README.md",
        repo_root / "ROADMAP.md",
        repo_root / "CONTRIBUTING.md",
        repo_root / "CODE_OF_CONDUCT.md",
        repo_root / "SECURITY.md",
        repo_root / "CHANGELOG.md",
        repo_root / "notebooks" / "spider_dev_eval_colab.ipynb",
    ]
    for doc in doc_files:
        content = doc.read_text(encoding="utf-8")
        assert "\u2014" not in content, f"Found em dash in {doc.name}"
        assert "\u2013" not in content, f"Found en dash in {doc.name}"
