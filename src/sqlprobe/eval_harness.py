"""Evaluation harness for Spider and BIRD with CSV and Markdown reporting."""

from __future__ import annotations

import csv
import json
import sqlite3
import time
import urllib.request
from collections import Counter
from pathlib import Path
from typing import Any

import duckdb
import sqlglot
from sqlglot import exp
from sqlglot.errors import ParseError

from sqlprobe.agent import SQLProbeAgent
from sqlprobe.llm import SQLGeneratorBackend, resolve_backend
from sqlprobe.models import (
    DatabaseSchema,
    EvalItemOutcome,
    EvalSample,
    EvalSummary,
)
from sqlprobe.safety import normalize_sql, strip_sql_fences
from sqlprobe.schema import execute_readonly, introspect_schema

SPIDER_VALIDATION_PARQUET_URL = (
    "https://huggingface.co/datasets/xlangai/spider/resolve/main/"
    "spider/validation-00000-of-00001.parquet"
)
SPIDER_TABLES_JSON_URL = (
    "https://raw.githubusercontent.com/taoyds/spider/master/"
    "evaluation_examples/examples/tables.json"
)


def _canonical_cell(val: Any) -> tuple[str, Any]:
    if val is None:
        return ("null", "")
    if isinstance(val, bool):
        return ("num", 1 if val else 0)
    if isinstance(val, int):
        return ("num", val)
    if isinstance(val, float):
        rounded = round(val, 6)
        if rounded.is_integer():
            return ("num", int(rounded))
        return ("num", rounded)
    text = str(val).strip()
    return ("str", text)


def _canonical_row(row: list[Any]) -> tuple[tuple[str, Any], ...]:
    return tuple(_canonical_cell(cell) for cell in row)


def _has_top_level_order_by(sql: str) -> bool:
    try:
        stmt = sqlglot.parse_one(strip_sql_fences(sql), read="sqlite")
    except ParseError:
        return "order by" in sql.lower()
    return stmt.args.get("order") is not None


def compare_execution_results(
    gold_rows: list[list[Any]],
    pred_rows: list[list[Any]],
    ordered: bool = False,
) -> bool:
    """Compare query output rows (order-sensitive when gold query has ORDER BY)."""
    if len(gold_rows) != len(pred_rows):
        return False
    canon_gold = [_canonical_row(r) for r in gold_rows]
    canon_pred = [_canonical_row(r) for r in pred_rows]
    if ordered:
        return canon_gold == canon_pred
    return Counter(canon_gold) == Counter(canon_pred)


def _strip_single_table_aliases(sql: str, dialect: str = "sqlite") -> str:
    """Normalize trivial single-table alias prefixes (e.g. `SELECT T1.a FROM t AS T1`)."""
    cleaned = strip_sql_fences(sql).strip().rstrip(";").strip()
    if not cleaned:
        return ""
    try:
        stmt = sqlglot.parse_one(cleaned, read=dialect)
    except ParseError:
        return normalize_sql(sql, dialect="sqlite")

    tables = list(stmt.find_all(exp.Table))
    subqueries = list(stmt.find_all(exp.Subquery))
    if len(tables) == 1 and not subqueries:
        tbl = tables[0]
        alias_name = tbl.alias
        if alias_name:
            tbl.set("alias", None)
            for col in stmt.find_all(exp.Column):
                if col.table and col.table.lower() == alias_name.lower():
                    col.set("table", None)

    return normalize_sql(stmt.sql(dialect=dialect), dialect="sqlite")


def is_exact_match(gold_sql: str, pred_sql: str, dialect: str = "sqlite") -> bool:
    """Check normalized AST equivalence between gold SQL and predicted SQL."""
    if not pred_sql or not pred_sql.strip():
        return False
    norm_gold = _strip_single_table_aliases(gold_sql, dialect=dialect)
    norm_pred = _strip_single_table_aliases(pred_sql, dialect=dialect)
    return bool(norm_gold) and norm_gold == norm_pred


def _resolve_sample_db_path(root: Path, db_path: str | None, db_id: str) -> Path:
    """Resolve db_path from a samples JSON file relative to dataset root and stay inside root."""
    root_resolved = root.resolve()
    if db_path:
        candidate = Path(db_path)
        resolved = (
            (root_resolved / candidate).resolve()
            if not candidate.is_absolute()
            else candidate.resolve()
        )
        try:
            resolved.relative_to(root_resolved)
        except ValueError as exc:
            raise ValueError(
                f"Sample db_path {db_path!r} resolves outside dataset root {root_resolved}"
            ) from exc
        return resolved
    return _resolve_db_file(root, db_id)


def _resolve_db_file(base_dir: Path, db_id: str) -> Path:
    candidates = [
        base_dir / "database" / db_id / f"{db_id}.sqlite",
        base_dir / "dev_databases" / db_id / f"{db_id}.sqlite",
        base_dir / db_id / f"{db_id}.sqlite",
        base_dir / f"{db_id}.sqlite",
        base_dir / f"{db_id}.db",
    ]
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return candidates[0]


def load_samples_from_json(
    samples_path: Path,
    db_root: Path | None = None,
    dataset_name: str = "custom",
    limit: int | None = None,
) -> list[EvalSample]:
    """Load Spider (`query`) or BIRD (`SQL` + `evidence`) records from a JSON file."""
    raw_items = json.loads(samples_path.read_text(encoding="utf-8"))
    if not isinstance(raw_items, list):
        raise ValueError(f"Expected JSON list of samples in {samples_path}")

    root = db_root or samples_path.parent
    samples: list[EvalSample] = []
    for idx, item in enumerate(raw_items):
        if limit is not None and len(samples) >= limit:
            break
        db_id = str(item["db_id"])
        gold_sql = str(item.get("query") or item.get("SQL") or item.get("sql") or "").strip()
        question = str(item["question"]).strip()
        sample_id = str(item.get("question_id", f"{dataset_name}-{idx:04d}"))
        resolved_db = _resolve_sample_db_path(root, item.get("db_path"), db_id)
        samples.append(
            EvalSample(
                sample_id=sample_id,
                dataset=dataset_name,
                db_id=db_id,
                db_path=str(resolved_db),
                question=question,
                gold_sql=gold_sql,
                evidence=item.get("evidence"),
                difficulty=item.get("difficulty"),
            )
        )
    return samples


def _download_file(url: str, dest: Path, timeout: float = 30.0, retries: int = 3) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    last_err: Exception | None = None
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "sqlprobe/0.1"})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                data = resp.read()
            tmp = dest.with_suffix(dest.suffix + ".part")
            tmp.write_bytes(data)
            tmp.replace(dest)
            return
        except Exception as exc:
            last_err = exc
            if attempt + 1 < retries:
                time.sleep(1.5 * (attempt + 1))
    assert last_err is not None
    raise last_err


def _extract_literals_by_column(queries: list[str]) -> tuple[dict[str, list[str]], list[float]]:
    """Extract string and numeric constants from gold SQL queries for realistic DB seeding."""
    col_strings: dict[str, list[str]] = {}
    numbers: list[float] = []
    for q in queries:
        try:
            stmt = sqlglot.parse_one(q, read="sqlite")
        except ParseError:
            continue
        for eq in stmt.find_all(exp.EQ, exp.NEQ, exp.Like, exp.ILike):
            left, right = eq.left, eq.right
            if isinstance(left, exp.Column) and isinstance(right, exp.Literal) and right.is_string:
                key = left.name.lower()
                vals = col_strings.setdefault(key, [])
                if right.this not in vals:
                    vals.append(str(right.this))
        for lit in stmt.find_all(exp.Literal):
            if not lit.is_string:
                try:
                    num = float(lit.this)
                    if num not in numbers:
                        numbers.append(num)
                except ValueError:
                    pass
    return col_strings, numbers


def _materialize_spider_sqlite(
    db_entry: dict[str, Any],
    dest_sqlite: Path,
    gold_queries: list[str],
) -> None:
    """Create a runnable SQLite database from a Spider `tables.json` schema entry."""
    dest_sqlite.parent.mkdir(parents=True, exist_ok=True)
    if dest_sqlite.exists():
        dest_sqlite.unlink()

    table_names: list[str] = db_entry["table_names_original"]
    col_names_orig: list[list[Any]] = db_entry["column_names_original"]
    col_types: list[str] = db_entry["column_types"]
    raw_pks: list[Any] = db_entry.get("primary_keys", [])
    raw_fks: list[list[int]] = db_entry.get("foreign_keys", [])

    pk_indices: set[int] = set()
    for pk in raw_pks:
        if isinstance(pk, list):
            pk_indices.update(int(x) for x in pk)
        else:
            pk_indices.add(int(pk))

    # Any column involved in an FK link to/from a numeric/PK column gets INTEGER affinity
    fk_linked_numeric: set[int] = set()
    for child_idx, parent_idx in raw_fks:
        if col_types[parent_idx] == "number" or parent_idx in pk_indices:
            fk_linked_numeric.add(child_idx)
            fk_linked_numeric.add(parent_idx)

    table_cols: dict[int, list[tuple[int, str, str]]] = {i: [] for i in range(len(table_names))}
    for col_idx, (tbl_idx, col_name) in enumerate(col_names_orig):
        if tbl_idx < 0:
            continue
        raw_t = col_types[col_idx] if col_idx < len(col_types) else "text"
        if col_idx in fk_linked_numeric or col_idx in pk_indices and raw_t == "number":
            sql_t = "INTEGER"
        elif raw_t == "number":
            sql_t = "REAL"
        else:
            sql_t = "TEXT"
        table_cols[tbl_idx].append((col_idx, str(col_name), sql_t))

    fks_by_table: dict[int, list[tuple[str, str, str]]] = {i: [] for i in range(len(table_names))}
    fk_parent_col: dict[int, int] = {}
    for child_idx, parent_idx in raw_fks:
        child_tbl = int(col_names_orig[child_idx][0])
        parent_tbl = int(col_names_orig[parent_idx][0])
        fks_by_table[child_tbl].append(
            (
                str(col_names_orig[child_idx][1]),
                table_names[parent_tbl],
                str(col_names_orig[parent_idx][1]),
            )
        )
        fk_parent_col[child_idx] = parent_idx

    col_strings, numbers = _extract_literals_by_column(gold_queries)
    base_nums = [n for n in numbers if n >= 0][:3] + [5.0, 15.0, 25.0, 50.0, 100.0]

    conn = sqlite3.connect(str(dest_sqlite))
    try:
        cur = conn.cursor()
        for tbl_idx, tbl_name in enumerate(table_names):
            cols = table_cols[tbl_idx]
            tbl_pks = [c_name for c_idx, c_name, _ in cols if c_idx in pk_indices]
            defs: list[str] = []
            for _, c_name, sql_t in cols:
                q_c = '"' + c_name.replace('"', '""') + '"'
                if len(tbl_pks) == 1 and c_name == tbl_pks[0]:
                    defs.append(f"{q_c} {sql_t} PRIMARY KEY")
                else:
                    defs.append(f"{q_c} {sql_t}")
            if len(tbl_pks) > 1:
                pk_list = ", ".join('"' + p.replace('"', '""') + '"' for p in tbl_pks)
                defs.append(f"PRIMARY KEY ({pk_list})")
            for local_c, ref_tbl, ref_c in fks_by_table[tbl_idx]:
                q_lc = '"' + local_c.replace('"', '""') + '"'
                q_rt = '"' + ref_tbl.replace('"', '""') + '"'
                q_rc = '"' + ref_c.replace('"', '""') + '"'
                defs.append(f"FOREIGN KEY ({q_lc}) REFERENCES {q_rt}({q_rc})")

            q_tbl = '"' + tbl_name.replace('"', '""') + '"'
            cur.execute(f"CREATE TABLE {q_tbl} ({', '.join(defs)})")

        # Seed 5 deterministic rows per table so queries return realistic non-empty results
        seeded_values: dict[int, list[Any]] = {}
        num_rows = 5
        # Insert parent tables before child tables
        remaining = list(range(len(table_names)))
        ordered_tbls: list[int] = []
        while remaining:
            progressed = False
            for t_idx in list(remaining):
                deps = {
                    int(col_names_orig[fk_parent_col[c_idx]][0])
                    for c_idx, _, _ in table_cols[t_idx]
                    if c_idx in fk_parent_col
                } - {t_idx}
                if deps.issubset(set(ordered_tbls)):
                    ordered_tbls.append(t_idx)
                    remaining.remove(t_idx)
                    progressed = True
            if not progressed:
                ordered_tbls.extend(remaining)
                break

        for tbl_idx in ordered_tbls:
            tbl_name = table_names[tbl_idx]
            cols = table_cols[tbl_idx]
            rows_to_insert: list[list[Any]] = [[] for _ in range(num_rows)]

            for c_idx, c_name, sql_t in cols:
                col_vals: list[Any] = []
                low = c_name.lower()
                if c_idx in fk_parent_col and fk_parent_col[c_idx] in seeded_values:
                    parent_vals = seeded_values[fk_parent_col[c_idx]]
                    if c_idx in pk_indices:
                        col_vals = list(parent_vals)
                    else:
                        # Leave one parent unreferenced so NOT IN / LEFT JOIN queries stay non-empty
                        active_parents = parent_vals[:-1] if len(parent_vals) > 1 else parent_vals
                        col_vals = [
                            active_parents[r % len(active_parents)] for r in range(num_rows)
                        ]
                elif c_idx in pk_indices:
                    if sql_t == "TEXT":
                        col_vals = [f"{low}_{r + 1}" for r in range(num_rows)]
                    else:
                        col_vals = [r + 1 for r in range(num_rows)]
                elif sql_t in ("INTEGER", "REAL"):
                    col_vals = []
                    for r in range(num_rows):
                        base_val = base_nums[r % len(base_nums)] + r
                        col_vals.append(int(base_val) if sql_t == "INTEGER" else float(base_val))
                else:
                    known_strs = col_strings.get(low, [])
                    col_vals = [
                        known_strs[r] if r < len(known_strs) else f"{c_name}_val_{r + 1}"
                        for r in range(num_rows)
                    ]

                seeded_values[c_idx] = col_vals
                for r in range(num_rows):
                    rows_to_insert[r].append(col_vals[r])

            q_tbl = '"' + tbl_name.replace('"', '""') + '"'
            placeholders = ", ".join("?" for _ in cols)
            cur.executemany(
                f"INSERT INTO {q_tbl} VALUES ({placeholders})",
                rows_to_insert,
            )
        conn.commit()
    finally:
        conn.close()


def ensure_spider_dev_slice(
    cache_dir: str | Path = ".sqlprobe_cache/spider-dev",
    limit: int = 50,
) -> Path:
    """Download Spider validation slice and build missing SQLite databases in `cache_dir`."""
    target_dir = Path(cache_dir)
    target_dir.mkdir(parents=True, exist_ok=True)

    parquet_path = target_dir / "validation.parquet"
    tables_path = target_dir / "tables.json"

    if not parquet_path.is_file():
        _download_file(SPIDER_VALIDATION_PARQUET_URL, parquet_path)
    if not tables_path.is_file():
        _download_file(SPIDER_TABLES_JSON_URL, tables_path)

    con = duckdb.connect(":memory:")
    try:
        rows = con.execute(
            "SELECT db_id, question, query FROM read_parquet(?) LIMIT ?",
            [str(parquet_path), int(limit)],
        ).fetchall()
    finally:
        con.close()

    records = [
        {"db_id": str(db_id), "question": str(question), "query": str(query)}
        for db_id, question, query in rows
    ]
    samples_json = target_dir / f"dev_limit_{int(limit)}.json"
    samples_json.write_text(json.dumps(records, indent=2), encoding="utf-8")

    tables_raw = json.loads(tables_path.read_text(encoding="utf-8"))
    schema_by_db = {str(entry["db_id"]): entry for entry in tables_raw}

    queries_by_db: dict[str, list[str]] = {}
    for rec in records:
        queries_by_db.setdefault(rec["db_id"], []).append(rec["query"])

    for db_id, db_queries in queries_by_db.items():
        sqlite_file = target_dir / "database" / db_id / f"{db_id}.sqlite"
        if not sqlite_file.is_file() and db_id in schema_by_db:
            _materialize_spider_sqlite(
                db_entry=schema_by_db[db_id],
                dest_sqlite=sqlite_file,
                gold_queries=db_queries,
            )

    return samples_json


def load_dataset_samples(
    dataset: str = "spider-dev",
    limit: int = 50,
    data_dir: str | Path | None = None,
    samples_file: str | Path | None = None,
) -> list[EvalSample]:
    """Resolve and load evaluation samples for `spider-dev`, `bird-dev`, or custom JSON."""
    if samples_file is not None:
        s_path = Path(samples_file)
        root = Path(data_dir) if data_dir else s_path.parent
        return load_samples_from_json(
            samples_path=s_path,
            db_root=root,
            dataset_name=dataset,
            limit=limit,
        )

    if data_dir is not None:
        d_path = Path(data_dir)
        candidate_names = ("dev.json", "bird_dev.json", "samples.json", f"dev_limit_{limit}.json")
        for candidate_name in candidate_names:
            candidate_json = d_path / candidate_name
            if candidate_json.is_file():
                return load_samples_from_json(
                    samples_path=candidate_json,
                    db_root=d_path,
                    dataset_name=dataset,
                    limit=limit,
                )
        if dataset == "spider-dev":
            generated_json = ensure_spider_dev_slice(cache_dir=d_path, limit=limit)
            return load_samples_from_json(
                samples_path=generated_json,
                db_root=d_path,
                dataset_name=dataset,
                limit=limit,
            )
        raise FileNotFoundError(f"No benchmark JSON found in {d_path} for dataset {dataset!r}.")

    if dataset == "spider-dev":
        default_cache = Path(".sqlprobe_cache") / "spider-dev"
        generated_json = ensure_spider_dev_slice(cache_dir=default_cache, limit=limit)
        return load_samples_from_json(
            samples_path=generated_json,
            db_root=default_cache,
            dataset_name=dataset,
            limit=limit,
        )

    raise FileNotFoundError(
        f"Dataset {dataset!r} requires --data-dir or --samples pointing to local benchmark files."
    )


def run_evaluation(
    samples: list[EvalSample],
    backend: SQLGeneratorBackend | None = None,
    *,
    dataset_name: str = "spider-dev",
    ask_back: bool = False,
) -> EvalSummary:
    """Run Exact Match and Execution Accuracy evaluation across benchmark samples."""
    active_backend = backend or resolve_backend()
    agent = SQLProbeAgent(backend=active_backend, ask_back=ask_back)

    schema_cache: dict[str, DatabaseSchema] = {}
    outcomes: list[EvalItemOutcome] = []

    for sample in samples:
        t0 = time.perf_counter()
        db_path = Path(sample.db_path)
        if not db_path.is_file():
            outcomes.append(
                EvalItemOutcome(
                    sample_id=sample.sample_id,
                    db_id=sample.db_id,
                    question=sample.question,
                    gold_sql=sample.gold_sql,
                    pred_sql="",
                    status="error",
                    valid_sql=False,
                    exact_match=False,
                    exec_match=False,
                    error=f"Database file missing: {db_path}",
                    latency_ms=round((time.perf_counter() - t0) * 1000, 2),
                )
            )
            continue

        key = str(db_path.resolve())
        if key not in schema_cache:
            schema_cache[key] = introspect_schema(db_path)
        schema = schema_cache[key]

        turn = agent.ask(
            db=db_path,
            question=sample.question,
            schema=schema,
            evidence=sample.evidence,
            execute=True,
            max_rows=1000,
        )
        elapsed_ms = round((time.perf_counter() - t0) * 1000, 2)

        pred_sql = turn.sql or ""
        valid_sql = bool(turn.validation and turn.validation.is_valid and turn.status == "ok")
        exact = is_exact_match(sample.gold_sql, pred_sql, dialect=schema.dialect)

        exec_ok = False
        err_msg = turn.error or ""
        if turn.status == "ok" and turn.result is not None:
            try:
                gold_res = execute_readonly(
                    db=db_path,
                    sql=sample.gold_sql,
                    dialect=schema.dialect,
                    max_rows=1000,
                )
                ordered = _has_top_level_order_by(sample.gold_sql)
                exec_ok = compare_execution_results(
                    gold_rows=gold_res.rows,
                    pred_rows=turn.result.rows,
                    ordered=ordered,
                )
            except Exception as exc:
                err_msg = f"Gold SQL execution error: {exc}"

        outcomes.append(
            EvalItemOutcome(
                sample_id=sample.sample_id,
                db_id=sample.db_id,
                question=sample.question,
                gold_sql=sample.gold_sql,
                pred_sql=pred_sql,
                status=turn.status,
                valid_sql=valid_sql,
                exact_match=exact,
                exec_match=exec_ok,
                asked_back=(turn.status == "needs_clarification"),
                error=err_msg,
                latency_ms=elapsed_ms,
            )
        )

    total = len(outcomes)
    valid_cnt = sum(1 for o in outcomes if o.valid_sql)
    em_cnt = sum(1 for o in outcomes if o.exact_match)
    ex_cnt = sum(1 for o in outcomes if o.exec_match)
    ask_cnt = sum(1 for o in outcomes if o.asked_back)

    denom = float(total) if total > 0 else 1.0
    return EvalSummary(
        dataset=dataset_name,
        total=total,
        valid_sql_count=valid_cnt,
        exact_match_count=em_cnt,
        exec_match_count=ex_cnt,
        ask_back_count=ask_cnt,
        valid_sql_rate=round(valid_cnt / denom, 4),
        exact_match_rate=round(em_cnt / denom, 4),
        exec_match_rate=round(ex_cnt / denom, 4),
        outcomes=outcomes,
    )


def _md_cell(text: str, max_len: int = 90) -> str:
    compact = " ".join(text.replace("|", "\\|").split())
    if len(compact) > max_len:
        return compact[: max_len - 3] + "..."
    return compact


def write_eval_reports(
    summary: EvalSummary,
    out_dir: str | Path = "reports",
    prefix: str = "eval",
) -> tuple[Path, Path]:
    """Write per-question outcomes to CSV and summary + outcomes table to Markdown."""
    out_path = Path(out_dir)
    out_path.mkdir(parents=True, exist_ok=True)
    csv_file = out_path / f"{prefix}_outcomes.csv"
    md_file = out_path / f"{prefix}_report.md"

    fieldnames = [
        "sample_id",
        "db_id",
        "status",
        "valid_sql",
        "exact_match",
        "exec_match",
        "asked_back",
        "latency_ms",
        "question",
        "gold_sql",
        "pred_sql",
        "error",
    ]
    with csv_file.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames)
        writer.writeheader()
        for item in summary.outcomes:
            writer.writerow({k: getattr(item, k) for k in fieldnames})

    valid_pct = summary.valid_sql_rate * 100
    em_pct = summary.exact_match_rate * 100
    ex_pct = summary.exec_match_rate * 100
    ask_pct = (summary.ask_back_count / max(summary.total, 1)) * 100
    md_lines = [
        f"# sqlprobe Evaluation Report ({summary.dataset})",
        "",
        "## Summary Metrics",
        "",
        "| Metric | Count | Rate |",
        "| --- | ---: | ---: |",
        f"| Total Questions | {summary.total} | 100.0% |",
        f"| Valid Safe SQL | {summary.valid_sql_count} | {valid_pct:.1f}% |",
        f"| Exact Match (EM) | {summary.exact_match_count} | {em_pct:.1f}% |",
        f"| Execution Accuracy (EX) | {summary.exec_match_count} | {ex_pct:.1f}% |",
        f"| Ask-Back Triggered | {summary.ask_back_count} | {ask_pct:.1f}% |",
        "",
        "## Per-Question Outcomes",
        "",
        "| ID | DB | EX | EM | Status | Question | Predicted SQL | Error |",
        "| --- | --- | :---: | :---: | --- | --- | --- | --- |",
    ]
    for item in summary.outcomes:
        ex_mark = "PASS" if item.exec_match else "FAIL"
        em_mark = "PASS" if item.exact_match else "FAIL"
        pred_fmt = f"`{_md_cell(item.pred_sql, 70)}`" if item.pred_sql else "-"
        err_fmt = _md_cell(item.error, 50) if item.error else "-"
        md_lines.append(
            f"| {item.sample_id} | {item.db_id} | {ex_mark} | {em_mark} | {item.status} "
            f"| {_md_cell(item.question, 60)} | {pred_fmt} | {err_fmt} |"
        )
    md_lines.append("")
    md_file.write_text("\n".join(md_lines), encoding="utf-8")
    return csv_file, md_file


def _failure_category(outcome: EvalItemOutcome) -> str:
    """Heuristic error bucket for human labeling exports."""
    if outcome.status == "needs_clarification":
        return "ask_back"
    if outcome.status == "refused":
        return "unsafe_sql"
    if not outcome.valid_sql:
        return "invalid_sql"
    if outcome.exec_match:
        return "passed"
    err = outcome.error.lower()
    pred = outcome.pred_sql.lower()
    if "unknown table" in err or "not in schema" in err:
        return "wrong_table"
    if "join" in pred or "join" in outcome.gold_sql.lower():
        if "join" not in pred and "join" in outcome.gold_sql.lower():
            return "missing_join"
        return "wrong_join"
    if "group by" in outcome.gold_sql.lower() and "group by" not in pred:
        return "missing_aggregation"
    if "where" in outcome.gold_sql.lower() and "where" not in pred:
        return "missing_filter"
    return "result_mismatch"


def export_failed_cases(
    summary: EvalSummary,
    export_path: str | Path,
    *,
    schema_ddl_by_db: dict[str, str] | None = None,
) -> Path:
    """Export failed evaluation outcomes to JSONL for human labeling."""
    dest = Path(export_path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    schema_ddl_by_db = schema_ddl_by_db or {}
    failures = [
        outcome
        for outcome in summary.outcomes
        if outcome.status != "ok" or not outcome.exec_match or not outcome.exact_match
    ]
    with dest.open("w", encoding="utf-8") as fh:
        for item in failures:
            record = {
                "sample_id": item.sample_id,
                "db_id": item.db_id,
                "question": item.question,
                "gold_sql": item.gold_sql,
                "pred_sql": item.pred_sql,
                "status": item.status,
                "valid_sql": item.valid_sql,
                "exact_match": item.exact_match,
                "exec_match": item.exec_match,
                "asked_back": item.asked_back,
                "error": item.error,
                "category": _failure_category(item),
                "schema_ddl": schema_ddl_by_db.get(item.db_id, ""),
            }
            fh.write(json.dumps(record, ensure_ascii=False) + "\n")
    return dest
