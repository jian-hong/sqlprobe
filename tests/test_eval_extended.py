"""Extended evaluation harness tests for coverage and export paths."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any
from unittest import mock

import pytest

from sqlprobe.eval_harness import (
    SPIDER_TABLES_JSON_URL,
    _download_file,
    _extract_literals_by_column,
    _failure_category,
    _has_top_level_order_by,
    _materialize_spider_sqlite,
    compare_execution_results,
    export_failed_cases,
    load_dataset_samples,
    load_samples_from_json,
    run_evaluation,
)
from sqlprobe.models import EvalItemOutcome, EvalSummary

MINI_SPIDER_ENTRY: dict[str, Any] = {
    "db_id": "mini_store",
    "table_names_original": ["items"],
    "column_names_original": [[-1, "*"], [0, "id"], [0, "name"], [0, "price"]],
    "column_types": ["text", "number", "text", "number"],
    "primary_keys": [1],
    "foreign_keys": [],
}


def test_compare_execution_results_bool_and_null() -> None:
    assert compare_execution_results([[True, None]], [[1, None]], ordered=True)
    assert not compare_execution_results([[True]], [[False]], ordered=False)


def test_has_top_level_order_by_on_invalid_sql() -> None:
    assert _has_top_level_order_by("SELECT * FROM broken WHERE") is False


def test_extract_literals_from_gold_queries() -> None:
    strings, numbers = _extract_literals_by_column(
        ["SELECT * FROM items WHERE name = 'Ada' AND price > 10.5"]
    )
    assert strings.get("name") == ["Ada"]
    assert numbers


def test_materialize_spider_sqlite_round_trip(tmp_path: Path) -> None:
    db_file = tmp_path / "mini_store.sqlite"
    _materialize_spider_sqlite(
        db_entry=MINI_SPIDER_ENTRY,
        dest_sqlite=db_file,
        gold_queries=["SELECT name FROM items WHERE price > 5"],
    )
    import sqlite3

    conn = sqlite3.connect(str(db_file))
    try:
        count = conn.execute("SELECT COUNT(*) FROM items").fetchone()[0]
        assert count == 5
    finally:
        conn.close()


def test_download_file_writes_bytes(tmp_path: Path) -> None:
    dest = tmp_path / "blob.bin"

    class _Resp:
        def read(self) -> bytes:
            return b"hello"

        def __enter__(self) -> _Resp:
            return self

        def __exit__(self, *args: object) -> None:
            return None

    with mock.patch("sqlprobe.eval_harness.urllib.request.urlopen", return_value=_Resp()):
        _download_file("http://example.invalid/file", dest, retries=1)
    assert dest.read_bytes() == b"hello"


def test_failure_category_heuristics() -> None:
    item = EvalItemOutcome(
        sample_id="1",
        db_id="db",
        question="q",
        gold_sql="SELECT a FROM t1 JOIN t2 ON t1.id=t2.id",
        pred_sql="SELECT a FROM t1",
        status="ok",
        valid_sql=True,
        exact_match=False,
        exec_match=False,
        error="",
    )
    assert _failure_category(item) == "missing_join"


def test_export_failed_cases_jsonl(tmp_path: Path) -> None:
    summary = EvalSummary(
        dataset="mini",
        total=2,
        valid_sql_count=2,
        exact_match_count=1,
        exec_match_count=1,
        outcomes=[
            EvalItemOutcome(
                sample_id="a",
                db_id="db",
                question="ok",
                gold_sql="SELECT 1",
                pred_sql="SELECT 1",
                status="ok",
                valid_sql=True,
                exact_match=True,
                exec_match=True,
            ),
            EvalItemOutcome(
                sample_id="b",
                db_id="db",
                question="bad",
                gold_sql="SELECT 1",
                pred_sql="SELECT 2",
                status="ok",
                valid_sql=True,
                exact_match=False,
                exec_match=False,
            ),
        ],
    )
    out = export_failed_cases(summary, tmp_path / "failures.jsonl")
    lines = out.read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 1
    row = json.loads(lines[0])
    assert row["sample_id"] == "b"
    assert row["category"]


def test_load_samples_from_json_rejects_non_list(tmp_path: Path) -> None:
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps({"db_id": "x"}), encoding="utf-8")
    with pytest.raises(ValueError):
        load_samples_from_json(bad)


def test_load_dataset_samples_missing_bird_raises(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        load_dataset_samples(dataset="bird-dev", data_dir=tmp_path, limit=5)


def test_run_evaluation_missing_database(toy_sqlite_db: Path, tmp_path: Path) -> None:
    samples_json = tmp_path / "samples.json"
    samples_json.write_text(
        json.dumps(
            [
                {
                    "db_id": "ghost",
                    "db_path": str(tmp_path / "missing.sqlite"),
                    "question": "Count rows",
                    "query": "SELECT COUNT(*) FROM customers",
                }
            ]
        ),
        encoding="utf-8",
    )
    samples = load_samples_from_json(samples_json)
    summary = run_evaluation(samples, dataset_name="ghost-mini")
    assert summary.outcomes[0].status == "error"
    assert "missing" in summary.outcomes[0].error.lower()


def test_ensure_spider_slice_builds_db(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    from sqlprobe.eval_harness import ensure_spider_dev_slice

    parquet = tmp_path / "validation.parquet"
    tables = tmp_path / "tables.json"
    parquet.write_bytes(b"PAR1")  # placeholder; duckdb read mocked below
    tables.write_text(json.dumps([MINI_SPIDER_ENTRY]), encoding="utf-8")

    def fake_download(url: str, dest: Path, **kwargs: object) -> None:
        del kwargs
        if url == SPIDER_TABLES_JSON_URL:
            dest.write_text(tables.read_text(encoding="utf-8"), encoding="utf-8")
        else:
            dest.write_bytes(parquet.read_bytes())

    monkeypatch.setattr("sqlprobe.eval_harness._download_file", fake_download)
    with mock.patch("duckdb.connect") as mock_connect:
        conn = mock_connect.return_value
        conn.execute.return_value.fetchall.return_value = [
            ("mini_store", "How many items?", "SELECT COUNT(*) FROM items")
        ]
        samples_path = ensure_spider_dev_slice(cache_dir=tmp_path, limit=1)
    assert samples_path.is_file()


def test_load_samples_resolves_relative_db_path(tmp_path: Path) -> None:
    import sqlite3

    from sqlprobe.eval_harness import load_samples_from_json

    db_dir = tmp_path / "database" / "shop"
    db_dir.mkdir(parents=True)
    db_file = db_dir / "shop.sqlite"
    conn = sqlite3.connect(db_file)
    conn.execute("CREATE TABLE items (id INTEGER)")
    conn.commit()
    conn.close()
    samples_path = tmp_path / "samples.json"
    samples_path.write_text(
        json.dumps(
            [
                {
                    "db_id": "shop",
                    "db_path": "database/shop/shop.sqlite",
                    "question": "How many items?",
                    "query": "SELECT COUNT(*) FROM items",
                }
            ]
        ),
        encoding="utf-8",
    )
    loaded = load_samples_from_json(samples_path, db_root=tmp_path)
    assert Path(loaded[0].db_path) == db_file.resolve()


def test_load_samples_rejects_db_path_outside_root(tmp_path: Path) -> None:
    from sqlprobe.eval_harness import load_samples_from_json

    samples_path = tmp_path / "samples.json"
    samples_path.write_text(
        json.dumps(
            [
                {
                    "db_id": "evil",
                    "db_path": "/etc/passwd",
                    "question": "hack",
                    "query": "SELECT 1",
                }
            ]
        ),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="outside dataset root"):
        load_samples_from_json(samples_path, db_root=tmp_path)
