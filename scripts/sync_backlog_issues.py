"""Idempotently open GitHub Issues for the 15 sqlprobe roadmap backlog items."""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.request
from typing import Any

BACKLOG_ITEMS: list[dict[str, str]] = [
    {
        "title": "BIRD dataset adapter and soft-match metrics",
        "body": (
            "## Summary\n"
            "Expand BIRD benchmark support with full directory discovery, evidence-aware prompt "
            "formatting, and soft-match / VES (Valid Efficiency Score) metrics alongside strict "
            "Execution Accuracy.\n\n"
            "## Acceptance Criteria\n"
            "- Support standard BIRD dev/mini-dev folder layouts out of the box.\n"
            "- Add column-order-tolerant and float-tolerance soft-match scoring.\n"
            "- Add unit tests covering BIRD evidence injection and soft-match edge cases."
        ),
    },
    {
        "title": "Postgres dialect via sqlglot",
        "body": (
            "## Summary\n"
            "Add PostgreSQL schema introspection (`information_schema` + `pg_constraint`) and "
            "sqlglot `postgres` dialect transpilation/validation.\n\n"
            "## Acceptance Criteria\n"
            "- Introspect tables, primary keys, foreign keys, and sample values on Postgres.\n"
            "- Validate and normalize PostgreSQL syntax (`ILIKE`, `::` casts, `DATE_TRUNC`).\n"
            "- Enforce read-only transaction execution (`SET TRANSACTION READ ONLY`)."
        ),
    },
    {
        "title": "Few-shot example store from past correct queries",
        "body": (
            "## Summary\n"
            "Persist verified `(question, schema_fingerprint, sql)` pairs and retrieve top-k "
            "similar examples at prompt construction time.\n\n"
            "## Acceptance Criteria\n"
            "- Lightweight local JSONL/SQLite store for verified examples.\n"
            "- Lexical/token retrieval of top-k examples scoped by schema similarity.\n"
            "- CLI flag `--few-shot <path>` on `sqlprobe ask` and `sqlprobe eval`."
        ),
    },
    {
        "title": "Self-consistency: generate N SQL, vote by execution result",
        "body": (
            "## Summary\n"
            "Sample N candidate SQL queries at non-zero temperature, execute valid candidates "
            "read-only, and select the majority-vote execution result cluster.\n\n"
            "## Acceptance Criteria\n"
            "- Configurable `--num-candidates N` parameter.\n"
            "- Filter out candidates that fail `validate_sql` or raise execution errors.\n"
            "- Group candidates by canonicalized result sets and pick majority winner."
        ),
    },
    {
        "title": "Manifest: bind which tables a session may read",
        "body": (
            "## Summary\n"
            "Allow callers to pass an explicit YAML/JSON table allowlist manifest so `sqlprobe` "
            "only exposes and permits queries against approved tables and columns.\n\n"
            "## Acceptance Criteria\n"
            "- Filter `DatabaseSchema` introspection output to manifest-approved tables.\n"
            "- Refuse queries in `validate_sql` that reference unapproved tables.\n"
            "- Unit tests verifying unauthorized table access is blocked."
        ),
    },
    {
        "title": "Streaming answer with evidence row citations",
        "body": (
            "## Summary\n"
            "Stream natural-language summaries backed by explicit row-level citations from the "
            "executed SQL result set.\n\n"
            "## Acceptance Criteria\n"
            "- Stream tokens from OpenAI-compatible SSE endpoints.\n"
            "- Attach deterministic row index / primary-key citations to reported numbers."
        ),
    },
    {
        "title": "Gradio / Streamlit chat UI",
        "body": (
            "## Summary\n"
            "Provide an optional interactive web UI showing the introspected schema, ask-back "
            "clarification turns, validated SQL, and result dataframe.\n\n"
            "## Acceptance Criteria\n"
            "- Optional UI extra (`pip install sqlprobe[ui]`).\n"
            "- Support uploading or pointing at a local SQLite/DuckDB file.\n"
            "- Render ask-back questions inline in the chat loop."
        ),
    },
    {
        "title": "Cost and latency dashboard for eval runs",
        "body": (
            "## Summary\n"
            "Track prompt/completion token usage, estimated USD cost, and p50/p95 latency per "
            "question during `sqlprobe eval`.\n\n"
            "## Acceptance Criteria\n"
            "- Record token counts from `/chat/completions` usage payloads.\n"
            "- Add p50/p95 latency and token cost columns to Markdown and CSV eval reports."
        ),
    },
    {
        "title": "Schema linking ablation study notebook",
        "body": (
            "## Summary\n"
            "Create a reproducible notebook measuring how sample values, foreign keys, and table "
            "pruning affect Spider/BIRD execution accuracy and prompt token count.\n\n"
            "## Acceptance Criteria\n"
            "- Compare full DDL vs pruned DDL vs DDL without sample values.\n"
            "- Report EX, EM, and average prompt tokens per configuration."
        ),
    },
    {
        "title": "Golden-set regression suite",
        "body": (
            "## Summary\n"
            "Curate a deterministic golden set of multi-join, aggregation, ask-back, and safety "
            "adversarial cases to gate releases in CI.\n\n"
            "## Acceptance Criteria\n"
            "- At least 50 curated cases across SQLite and DuckDB.\n"
            "- Automated regression threshold check in pytest."
        ),
    },
    {
        "title": "Docker image with DuckDB sample warehouse",
        "body": (
            "## Summary\n"
            "Publish a lightweight `Dockerfile` bundling `sqlprobe` and a pre-seeded DuckDB "
            "analytics warehouse for zero-setup evaluation and demos.\n\n"
            "## Acceptance Criteria\n"
            "- Multi-stage Python 3.12-slim Dockerfile.\n"
            "- Preloaded DuckDB sample warehouse with documented example queries."
        ),
    },
    {
        "title": "MCP tool wrapping sqlprobe ask",
        "body": (
            "## Summary\n"
            "Expose `sqlprobe ask` and `sqlprobe schema` as Model Context Protocol (MCP) tools "
            "so IDE and desktop agents can query local SQLite/DuckDB databases safely.\n\n"
            "## Acceptance Criteria\n"
            "- Stdio MCP server exposing `sqlprobe_schema` and `sqlprobe_ask`.\n"
            "- Preserve ask-back clarification responses and read-only safety enforcement."
        ),
    },
    {
        "title": "Compare three models side-by-side on Spider",
        "body": (
            "## Summary\n"
            "Support multi-model matrix runs in `sqlprobe eval` and emit a unified comparison "
            "table across Exact Match, Execution Accuracy, valid SQL rate, and latency.\n\n"
            "## Acceptance Criteria\n"
            "- Accept multiple `--model` specifications in one eval run.\n"
            "- Generate a combined Markdown comparison report and per-question diff matrix."
        ),
    },
    {
        "title": "Export wrong cases for human labeling",
        "body": (
            "## Summary\n"
            "Add an export mode that extracts failed `EvalItemOutcome` cases (gold vs predicted "
            "SQL, schema DDL, and result diff) into a reviewable JSONL/CSV bundle.\n\n"
            "## Acceptance Criteria\n"
            "- CLI flag `--export-failures <path>` on `sqlprobe eval`.\n"
            "- Include categorization fields (`wrong_join`, `wrong_filter`, `ambiguous_gold`)."
        ),
    },
    {
        "title": "Paper-style README with method diagram",
        "body": (
            "## Summary\n"
            "Add an architecture diagram (SVG/Mermaid) and benchmark methodology write-up "
            "detailing schema introspection, ask-back gating, and sqlglot AST verification.\n\n"
            "## Acceptance Criteria\n"
            "- End-to-end pipeline diagram in `README.md`.\n"
            "- Reproducible benchmark table comparing offline baseline vs open-weight LLMs."
        ),
    },
]


def _github_request(
    method: str,
    url: str,
    token: str,
    payload: dict[str, Any] | None = None,
) -> Any:
    headers = {
        "Accept": "application/vnd.github+json",
        "Authorization": f"Bearer {token}",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "sqlprobe-backlog-sync",
    }
    data = None
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.loads(resp.read().decode("utf-8"))


def sync_issues(repo: str, token: str, dry_run: bool = False) -> list[str]:
    created_urls: list[str] = []
    if dry_run:
        for idx, item in enumerate(BACKLOG_ITEMS, start=1):
            print(f"[DRY-RUN {idx:02d}/15] [enhancement] {item['title']}")
        return created_urls

    existing_url = f"https://api.github.com/repos/{repo}/issues?state=all&per_page=100"
    existing_items = _github_request("GET", existing_url, token=token)
    existing_titles = {
        str(it["title"]).strip().lower()
        for it in existing_items
        if "pull_request" not in it
    }

    create_url = f"https://api.github.com/repos/{repo}/issues"
    for item in BACKLOG_ITEMS:
        title = item["title"]
        if title.lower() in existing_titles:
            print(f"Skipping existing issue: {title}")
            continue
        created = _github_request(
            "POST",
            create_url,
            token=token,
            payload={
                "title": title,
                "body": item["body"],
                "labels": ["enhancement"],
            },
        )
        html_url = str(created["html_url"])
        created_urls.append(html_url)
        print(f"Created issue: {html_url}")

    return created_urls


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Create GitHub enhancement issues for the 15 sqlprobe backlog items."
    )
    parser.add_argument(
        "--repo",
        default=os.environ.get("GITHUB_REPOSITORY", "jian-hong/sqlprobe"),
        help="Target owner/repo (default: jian-hong/sqlprobe).",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print the 15 backlog issues without calling the GitHub API.",
    )
    args = parser.parse_args()

    if args.dry_run:
        sync_issues(repo=args.repo, token="", dry_run=True)
        return 0

    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN") or ""
    if not token:
        print(
            "Error: GITHUB_TOKEN or GH_TOKEN environment variable is required.",
            file=sys.stderr,
        )
        return 1

    sync_issues(repo=args.repo, token=token, dry_run=False)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
