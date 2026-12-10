# sqlprobe

**Text-to-SQL agent with ask-back clarifications, plus an evaluation harness for Spider and BIRD.**

[![CI](https://github.com/jian-hong/sqlprobe/actions/workflows/ci.yml/badge.svg)](https://github.com/jian-hong/sqlprobe/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue.svg)](https://www.python.org/downloads/)

![sqlprobe interactive ask-back demo](assets/demo.gif)

Natural-language questions often hide missing filters, ambiguous metrics, or table choices. `sqlprobe` introspects SQLite and DuckDB, asks clarifying questions before it guesses, validates SQL with `sqlglot`, and benchmarks Text-to-SQL systems on Spider and BIRD with reproducible scripts under `benchmarks/`.

## Why

Most Text-to-SQL demos jump straight from question to SQL, which fails when users say "top customers" without defining a metric or "recent orders" without a date window. Production agents also need read-only guarantees and schema binding so a model cannot emit DDL or scan arbitrary files. sqlprobe combines schema-grounded ask-back, a sqlglot safety gate, and an offline-friendly evaluation harness so you can measure execution accuracy without paid GPUs or live API keys.

## 60-second quickstart

Copy-paste (verified in CI by `tests/test_smoke_quickstart.py`):

```bash
pip install -e ".[dev]"
python scripts/create_demo_db.py
sqlprobe ask --db data/demo_store.sqlite --offline \
  --clarify "sum of orders.total_amount" \
  "Show top 3 customers"
```

You should see ranked customer names and a `SUM(orders.total_amount)` join query. Record the terminal walkthrough yourself with `scripts/record_demo_gif.sh` (requires [vhs](https://github.com/charmbracelet/vhs)).

## Features

- **Schema introspection (SQLite + DuckDB):** Tables, columns, keys, FK links, row counts, and sample values rendered as compact DDL context.
- **Ask-back clarifications:** Detects vague rankings, relative dates, ambiguous shared columns, and ungrounded prompts before SQL generation.
- **sqlglot safety gate:** Blocks multi-statement SQL, DDL/DML/admin commands, and external file readers; validates table names against live schema.
- **OpenAI-compatible + offline backend:** Works with any `/v1/chat/completions` endpoint or `--offline` deterministic synthesizer for CI and local use.
- **Spider/BIRD evaluation:** Exact Match and Execution Accuracy with CSV/Markdown reports and `--export-failures` JSONL export for labeling.
- **Reproducible benchmarks:** `benchmarks/run_measurements.py` records coverage, latency, and Spider-dev offline metrics into committed result files.

## Architecture

```mermaid
flowchart LR
  U[User question] --> AB[Ask-back heuristics]
  AB -->|clarify| U
  AB --> G[SQL generator\nLLM or offline]
  S[(SQLite / DuckDB)] --> INT[Schema introspection]
  INT --> AB
  INT --> G
  G --> SG[sqlglot safety gate]
  SG -->|refuse| U
  SG --> EX[Read-only execution]
  EX --> T[Result table]
  G --> EV[Eval harness\nSpider / BIRD]
  EV --> R[CSV + Markdown reports]
```

## Benchmark results (offline baseline)

Raw numbers live in [`benchmarks/results/measurements.json`](benchmarks/results/measurements.json). Regenerate locally:

```bash
python scripts/download_spider_fixture.py --out-dir .sqlprobe_cache/spider-dev --limit 50
python benchmarks/run_measurements.py --spider-limit 50 --latency-runs 30
python benchmarks/render_charts.py
python scripts/update_readme_benchmarks.py
```

| Metric | Value | Proof file |
| --- | ---: | --- |
| Pytest tests collected | 73 | `benchmarks/results/measurements.json` (`tests_collected`) |
| Line coverage (`sqlprobe`) | 85.28% | `benchmarks/results/coverage.json` via `run_measurements.py` |
| Spider-dev offline Valid SQL | 100.0% (n=50) | `benchmarks/results/measurements.json` |
| Spider-dev offline Exact Match | 8.0% | same |
| Spider-dev offline Execution Accuracy | 14.0% | same |
| Demo ask p50 latency (offline) | 1.85 ms | `benchmarks/results/measurements.json` (`demo_ask_latency`) |
| Spider eval p50 per question (offline) | 1.18 ms | same (`spider_offline_eval.latency_ms`) |
| Measurement date (UTC) | 2026-12-10T10:24:09+00:00 | `benchmarks/results/measurements.json` (`recorded_at_utc`) |
| Runner note | Linux-6.18.67+-x86_64-with-glibc2.39 | `benchmarks/results/measurements.json` (`environment.platform`) |

![Spider-dev offline metrics](docs/images/spider_offline_metrics.png)

## Comparison (honest)

| Capability | sqlprobe (this repo) | [Vanna](https://github.com/vanna-ai/vanna) | Raw `sqlglot` |
| --- | --- | --- | --- |
| Ask-back before SQL | Built-in schema heuristics + optional LLM `CLARIFY` | Depends on prompt/RAG configuration | None |
| Read-only execution gate | Default AST checks + SQLite authorizer | Depends on deployment wrapper | Parse/validate only |
| Spider/BIRD batch eval | CLI + CSV/Markdown + failure export | Not the core focus | None |
| Offline / zero API key path | First-class `--offline` backend | Typically needs a hosted LLM | N/A |
| Maturity | v0.1.0 MVP | Widely used library | Low-level SQL toolkit |

sqlprobe is narrower than full RAG agents: it focuses on schema-grounded ask-back, safety, and reproducible Text-to-SQL evaluation rather than general analytics chat.

## Evaluation CLI

```bash
sqlprobe eval --dataset spider-dev --limit 50 --offline --out-dir reports \
  --export-failures reports/failures.jsonl
```

## Roadmap

See [ROADMAP.md](ROADMAP.md) for planned work. Items labeled `good first issue` or `help wanted` in GitHub Issues are ideal starter tasks (export quality, docs, dialect adapters). Run `scripts/sync_backlog_issues.py` after merging to seed enhancement issues.

## Contributing

Read [CONTRIBUTING.md](CONTRIBUTING.md), [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md), and [SECURITY.md](SECURITY.md). Pick a [`good first issue`](https://github.com/jian-hong/sqlprobe/issues?q=label%3A%22good+first+issue%22) or [`help wanted`](https://github.com/jian-hong/sqlprobe/issues?q=label%3Ahelp+wanted) issue, or file a bug with the issue templates under `.github/ISSUE_TEMPLATE/`.

## Author

Jian Hong (Gerald) Oo

## License

MIT. See [LICENSE](LICENSE) and [CHANGELOG.md](CHANGELOG.md).