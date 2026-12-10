"""Download a tiny Spider validation subset for local testing and CI."""

from __future__ import annotations

import argparse
from pathlib import Path

from sqlprobe.eval_harness import ensure_spider_dev_slice


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Download a lightweight Spider validation slice and build its SQLite schemas."
    )
    parser.add_argument(
        "--out-dir",
        default=".sqlprobe_cache/spider-dev",
        help="Destination directory for the Spider subset (default: .sqlprobe_cache/spider-dev).",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=20,
        help="Number of Spider validation examples to materialize (default: 20).",
    )
    args = parser.parse_args()
    samples_json = ensure_spider_dev_slice(cache_dir=Path(args.out_dir), limit=args.limit)
    print(f"Ready: {samples_json}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
