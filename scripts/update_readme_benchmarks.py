#!/usr/bin/env python3
"""Inject benchmark numbers from benchmarks/results/measurements.json into README.md."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
README = ROOT / "README.md"
METRICS = ROOT / "benchmarks" / "results" / "measurements.json"


def main() -> int:
    if not METRICS.is_file():
        print(f"Missing metrics file: {METRICS}", file=sys.stderr)
        return 1
    data = json.loads(METRICS.read_text(encoding="utf-8"))
    spider = data["spider_offline_eval"]
    demo = data["demo_ask_latency"]
    text = README.read_text(encoding="utf-8")
    replacements = {
        "MEASURE_TESTS": str(data["tests_collected"]),
        "MEASURE_COVERAGE": f"{data['coverage_percent']:.2f}",
        "MEASURE_VALID": f"{spider['valid_sql_rate'] * 100:.1f}",
        "MEASURE_EM": f"{spider['exact_match_rate'] * 100:.1f}",
        "MEASURE_EX": f"{spider['exec_match_rate'] * 100:.1f}",
        "MEASURE_N": str(spider["limit"]),
        "MEASURE_P50_MS": f"{demo['latency_ms']['p50']:.2f}",
        "MEASURE_SPIDER_P50_MS": f"{spider['latency_ms']['p50']:.2f}",
        "MEASURE_DATE": str(data["recorded_at_utc"]),
        "MEASURE_PLATFORM": str(data["environment"]["platform"]),
    }
    missing = [key for key in replacements if key not in text]
    if missing:
        print(
            "README.md is missing benchmark placeholders: " + ", ".join(missing),
            file=sys.stderr,
        )
        return 1
    for key, val in replacements.items():
        text = text.replace(key, val)
    README.write_text(text, encoding="utf-8")
    print(f"Updated {README} from {METRICS}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
