#!/usr/bin/env python3
"""Inject benchmark numbers from benchmarks/results/measurements.json into README.md."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
README = ROOT / "README.md"
METRICS = ROOT / "benchmarks" / "results" / "measurements.json"

_TABLE_HEADER = "| Metric | Value | Proof file |"


def _bench_values(data: dict[str, object]) -> dict[str, str]:
    spider = data["spider_offline_eval"]
    demo = data["demo_ask_latency"]
    assert isinstance(spider, dict) and isinstance(demo, dict)
    return {
        "Pytest tests collected": str(data["tests_collected"]),
        "Line coverage (`sqlprobe`)": f"{data['coverage_percent']:.2f}%",
        "Spider-dev offline Valid SQL": (
            f"{spider['valid_sql_rate'] * 100:.1f}% (n={spider['limit']})"
        ),
        "Spider-dev offline Exact Match": f"{spider['exact_match_rate'] * 100:.1f}%",
        "Spider-dev offline Execution Accuracy": f"{spider['exec_match_rate'] * 100:.1f}%",
        "Demo ask p50 latency (offline)": f"{demo['latency_ms']['p50']:.2f} ms",
        "Spider eval p50 per question (offline)": f"{spider['latency_ms']['p50']:.2f} ms",
        "Measurement date (UTC)": str(data["recorded_at_utc"]),
        "Runner note": str(data["environment"]["platform"]),
    }


def update_benchmark_table(text: str, values_by_metric: dict[str, str]) -> tuple[str, int]:
    lines = text.splitlines(keepends=True)
    in_table = False
    updated = 0
    out: list[str] = []
    for line in lines:
        stripped = line.rstrip("\n")
        if stripped == _TABLE_HEADER:
            in_table = True
            out.append(line)
            continue
        if in_table:
            if not stripped.startswith("|"):
                in_table = False
                out.append(line)
                continue
            if stripped.startswith("| ---"):
                out.append(line)
                continue
            parts = [p.strip() for p in stripped.strip("|").split("|")]
            if len(parts) >= 3 and parts[0] in values_by_metric:
                new_val = values_by_metric[parts[0]]
                if parts[1] != new_val:
                    updated += 1
                out.append(f"| {parts[0]} | {new_val} | {parts[2]} |\n")
                continue
        out.append(line)
    return "".join(out), updated


def main() -> int:
    if not METRICS.is_file():
        print(f"Missing metrics file: {METRICS}", file=sys.stderr)
        return 1
    data = json.loads(METRICS.read_text(encoding="utf-8"))
    text = README.read_text(encoding="utf-8")
    if _TABLE_HEADER not in text:
        print(f"README.md missing benchmark table header: {_TABLE_HEADER}", file=sys.stderr)
        return 1
    values = _bench_values(data)
    new_text, updated_rows = update_benchmark_table(text, values)
    if updated_rows == 0 and new_text == text:
        missing_metrics = [name for name in values if f"| {name} |" not in text]
        if missing_metrics:
            print(
                "README.md benchmark table is missing rows: " + ", ".join(missing_metrics),
                file=sys.stderr,
            )
            return 1
    README.write_text(new_text, encoding="utf-8")
    print(f"Updated {updated_rows} benchmark row(s) in {README} from {METRICS}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
