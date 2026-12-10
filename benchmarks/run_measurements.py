#!/usr/bin/env python3
"""Record reproducible benchmark and repo stats for README tables.

Example:
    python benchmarks/run_measurements.py --spider-limit 50 --latency-runs 30
"""

from __future__ import annotations

import argparse
import json
import platform
import statistics
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
RESULTS_DIR = REPO_ROOT / "benchmarks" / "results"
if str(REPO_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "src"))


def _utc_now() -> str:
    return datetime.now(tz=UTC).replace(microsecond=0).isoformat()


def _latency_percentiles(values: list[float]) -> dict[str, float]:
    if not values:
        return {"p50": 0.0, "p95": 0.0}
    p50 = round(statistics.median(values), 2)
    if len(values) >= 20:
        p95 = round(statistics.quantiles(values, n=20)[-1], 2)
    else:
        p95 = round(max(values), 2)
    return {"p50": p50, "p95": p95}


def _run_pytest_collect() -> int:
    proc = subprocess.run(
        [sys.executable, "-m", "pytest", "--collect-only", "-q", "-o", "addopts="],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr or proc.stdout)
    for line in reversed(proc.stdout.splitlines()):
        line = line.strip()
        if " tests collected" in line:
            return int(line.split()[0])
    raise RuntimeError(f"Could not parse pytest collect output:\n{proc.stdout}")


def _run_coverage_json(out_path: Path) -> float:
    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "--cov=sqlprobe",
            "--cov-report=json:" + str(out_path),
            "-q",
            "-o",
            "addopts=",
            "--cov-fail-under=0",
        ],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr or proc.stdout)
    payload = json.loads(out_path.read_text(encoding="utf-8"))
    return float(payload["totals"]["percent_covered"])


def _run_spider_offline_eval(limit: int, cache_dir: Path) -> dict[str, object]:
    from sqlprobe.eval_harness import load_dataset_samples, run_evaluation
    from sqlprobe.llm import HeuristicOfflineBackend

    samples = load_dataset_samples(
        dataset="spider-dev",
        limit=limit,
        data_dir=cache_dir,
    )
    t0 = time.perf_counter()
    summary = run_evaluation(
        samples=samples,
        backend=HeuristicOfflineBackend(),
        dataset_name="spider-dev",
        ask_back=False,
    )
    elapsed_s = time.perf_counter() - t0
    latencies = [o.latency_ms for o in summary.outcomes if o.latency_ms > 0]
    return {
        "dataset": "spider-dev",
        "backend": "HeuristicOfflineBackend",
        "limit": limit,
        "total": summary.total,
        "valid_sql_count": summary.valid_sql_count,
        "valid_sql_rate": summary.valid_sql_rate,
        "exact_match_count": summary.exact_match_count,
        "exact_match_rate": summary.exact_match_rate,
        "exec_match_count": summary.exec_match_count,
        "exec_match_rate": summary.exec_match_rate,
        "wall_clock_seconds": round(elapsed_s, 3),
        "latency_ms": _latency_percentiles(latencies),
    }


def _run_demo_ask_latency(runs: int) -> dict[str, object]:
    from sqlprobe import SQLProbeAgent
    from sqlprobe.llm import HeuristicOfflineBackend

    db_path = REPO_ROOT / "data" / "demo_store.sqlite"
    if not db_path.is_file():
        subprocess.run([sys.executable, "scripts/create_demo_db.py"], cwd=REPO_ROOT, check=True)
    agent = SQLProbeAgent(backend=HeuristicOfflineBackend(), ask_back=False)
    timings: list[float] = []
    for _ in range(runs):
        t0 = time.perf_counter()
        turn = agent.ask(
            db_path,
            "Show top 3 customers",
            clarification="sum of orders.total_amount",
            execute=True,
        )
        timings.append((time.perf_counter() - t0) * 1000.0)
        if turn.status != "ok":
            raise RuntimeError(f"demo ask failed: {turn.error}")
    return {
        "question": "Show top 3 customers",
        "clarification": "sum of orders.total_amount",
        "database": str(db_path.relative_to(REPO_ROOT)),
        "runs": runs,
        "latency_ms": _latency_percentiles(timings),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Capture sqlprobe benchmark measurements.")
    parser.add_argument("--spider-limit", type=int, default=50)
    parser.add_argument("--latency-runs", type=int, default=30)
    parser.add_argument(
        "--cache-dir",
        default=str(REPO_ROOT / ".sqlprobe_cache" / "spider-dev"),
        help="Spider validation cache directory.",
    )
    args = parser.parse_args()

    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    coverage_path = RESULTS_DIR / "coverage.json"

    measurements = {
        "recorded_at_utc": _utc_now(),
        "command": " ".join(sys.argv),
        "environment": {
            "platform": platform.platform(),
            "python": platform.python_version(),
            "processor": platform.processor() or platform.machine(),
            "note": "Cloud agent Ubuntu runner measurements; re-run locally for your hardware.",
        },
        "tests_collected": _run_pytest_collect(),
        "coverage_percent": round(_run_coverage_json(coverage_path), 2),
        "coverage_file": str(coverage_path.relative_to(REPO_ROOT)),
        "spider_offline_eval": _run_spider_offline_eval(
            limit=args.spider_limit,
            cache_dir=Path(args.cache_dir),
        ),
        "demo_ask_latency": _run_demo_ask_latency(runs=args.latency_runs),
    }

    out_json = RESULTS_DIR / "measurements.json"
    out_json.write_text(json.dumps(measurements, indent=2), encoding="utf-8")
    print(f"Wrote {out_json}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
