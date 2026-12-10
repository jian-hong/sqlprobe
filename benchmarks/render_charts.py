#!/usr/bin/env python3
"""Render benchmark charts from benchmarks/results/measurements.json."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import matplotlib.pyplot as plt

REPO_ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--input",
        default=str(REPO_ROOT / "benchmarks" / "results" / "measurements.json"),
    )
    parser.add_argument(
        "--output",
        default=str(REPO_ROOT / "docs" / "images" / "spider_offline_metrics.png"),
    )
    args = parser.parse_args()

    payload = json.loads(Path(args.input).read_text(encoding="utf-8"))
    spider = payload["spider_offline_eval"]
    labels = ["Valid SQL", "Exact Match", "Execution Accuracy"]
    rates = [
        spider["valid_sql_rate"] * 100,
        spider["exact_match_rate"] * 100,
        spider["exec_match_rate"] * 100,
    ]

    out_path = Path(args.output)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    fig, ax = plt.subplots(figsize=(7, 4.5))
    bars = ax.bar(labels, rates, color=["#4C78A8", "#F58518", "#54A24B"])
    ax.set_ylim(0, 100)
    ax.set_ylabel("Rate (%)")
    ax.set_title(
        f"Spider-dev offline eval (n={spider['limit']}, {payload['recorded_at_utc'][:10]})"
    )
    for bar, val in zip(bars, rates, strict=True):
        ax.text(
            bar.get_x() + bar.get_width() / 2,
            val + 1.5,
            f"{val:.1f}%",
            ha="center",
            va="bottom",
            fontsize=10,
        )
    fig.tight_layout()
    fig.savefig(out_path, dpi=144)
    plt.close(fig)
    print(f"Wrote {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
