# sqlprobe

[![CI](https://github.com/jian-hong/sqlprobe/actions/workflows/ci.yml/badge.svg)](https://github.com/jian-hong/sqlprobe/actions/workflows/ci.yml)

**Text-to-SQL agent with ask-back clarifications, plus an evaluation harness for Spider and BIRD.**

`sqlprobe` introspects SQLite and DuckDB schemas, detects underspecified or ambiguous questions before guessing SQL, validates every candidate query through `sqlglot` AST guardrails, and benchmarks models on Spider and BIRD with CSV and Markdown reports.

![sqlprobe interactive ask-back demo](assets/demo.gif)

## Features

- **Schema introspection for SQLite and DuckDB:** Extracts tables, column types, nullability, primary keys, foreign keys, row counts, and distinct sample values, then renders compact DDL context.
- **Ask-back clarifications before SQL generation:** Catches vague rankings (`"top customers"` without a metric), unbounded relative dates (`"recent orders"`), shared columns across multiple tables, and ungrounded prompts before running guesswork queries.
- **Read-only SQL safety gate (`sqlglot`):** Parses candidate SQL, strips Markdown fences, rejects multi-statement payloads, blocks DDL/DML/admin commands (`DROP`, `DELETE`, `UPDATE`, `INSERT`, `ALTER`, `ATTACH`, `PRAGMA`, `COPY`) and external file scanners (`read_csv_auto`, `read_parquet`), verifies referenced tables against the live schema, and executes over read-only connections.
- **OpenAI-compatible + offline modes:** Works with any `/v1/chat/completions` endpoint (OpenAI, Gemini OpenAI-compat, Groq, Together, Ollama, vLLM) and ships a deterministic schema-grounded offline synthesizer (`--offline`) for local testing and CI without API keys.
- **Spider and BIRD evaluation harness:** Computes normalized AST Exact Match (EM) and Execution Accuracy (EX) and outputs per-question CSV and Markdown reports.

## Installation

Requires **Python 3.11+**.

```bash
git clone https://github.com/jian-hong/sqlprobe.git
cd sqlprobe
python -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
```

## Quickstart

### 1. Build the local demo databases

```bash
python scripts/create_demo_db.py
```

This creates `data/demo_store.sqlite` (`customers`, `orders`) and `data/demo_warehouse.duckdb` (`departments`, `projects`).

### 2. Inspect a database schema

```bash
sqlprobe schema --db data/demo_store.sqlite
sqlprobe schema --db data/demo_warehouse.duckdb
```

### 3. Ask an ambiguous question (interactive ask-back -> clarified SQL -> table)

```bash
sqlprobe ask --db data/demo_store.sqlite --offline --interactive "Show top 3 customers"
```

Example session:

```text
Clarification needed before generating SQL:
  1. Which metric should define the ranking (for example: orders.total_amount, orders.item_count, COUNT(orders))?
Clarification> sum of orders.total_amount
SQL: SELECT customers.name, SUM(orders.total_amount) AS total_amount FROM customers JOIN orders ON customers.id = orders.customer_id GROUP BY customers.id, customers.name ORDER BY total_amount DESC LIMIT 3
+----------------+--------------+
| name           | total_amount |
+----------------+--------------+
| Grace Hopper   | 950.5        |
| Ada Lovelace   | 725.0        |
| Barbara Liskov | 515.0        |
+----------------+--------------+
```

You can also pass clarifications non-interactively with `--clarify`:

```bash
sqlprobe ask --db data/demo_store.sqlite --offline \
  --clarify "sum of orders.total_amount" \
  "Show top 3 customers"
```

### 4. Python API

```python
from sqlprobe import SQLProbeAgent, format_result_table

agent = SQLProbeAgent()  # Uses OpenAI-compatible API if configured, else offline backend

turn = agent.ask("data/demo_store.sqlite", "Show top 2 customers")
if turn.status == "needs_clarification":
    print("Clarify:", turn.clarifying_questions)
    turn = agent.ask(
        "data/demo_store.sqlite",
        "Show top 2 customers",
        clarification="Rank by sum of orders.total_amount",
    )

print("SQL:", turn.sql)
if turn.result is not None:
    print(format_result_table(turn.result))
```

## Evaluation Harness (Spider and BIRD)

Run a 50-question evaluation on `spider-dev` (automatically fetches a lightweight validation slice and builds runnable SQLite schemas in `.sqlprobe_cache/spider-dev` if local Spider files are not already present):

```bash
sqlprobe eval --dataset spider-dev --limit 50
```

Force the deterministic offline baseline (zero API keys):

```bash
sqlprobe eval --dataset spider-dev --limit 50 --offline --out-dir reports
```

Evaluate against a local Spider or BIRD checkout:

```bash
# Local Spider directory (expects dev.json + database/<db_id>/<db_id>.sqlite)
sqlprobe eval --dataset spider-dev --data-dir /path/to/spider --limit 50

# Local BIRD directory (expects dev.json + dev_databases/<db_id>/<db_id>.sqlite)
sqlprobe eval --dataset bird-dev --data-dir /path/to/bird --limit 50
```

Each run writes two artifacts in `--out-dir` (default `reports/`):
- `<dataset>_outcomes.csv` - per-question status, validity, EM, EX, latency, gold SQL, predicted SQL, and errors.
- `<dataset>_report.md` - summary metric table plus formatted per-question outcome breakdown.

## Demo and Google Colab Notebook

- **Terminal walkthrough GIF:** Shown at the top of this README (`assets/demo.gif`), illustrating `ambiguous question -> ask-back -> clarified SQL -> result table`.
- **Google Colab evaluation notebook:** Open [`notebooks/spider_dev_eval_colab.ipynb`](https://colab.research.google.com/github/jian-hong/sqlprobe/blob/main/notebooks/spider_dev_eval_colab.ipynb) in Google Colab (or Jupyter) to run `sqlprobe eval --dataset spider-dev --limit 50` against a free-tier OpenAI-compatible model endpoint (such as Google AI Studio `gemini-2.0-flash` or Groq `llama-3.3-70b-versatile`).

## Connecting an OpenAI-Compatible LLM

Set environment variables (or pass `--base-url` and `--model` on the CLI):

| Variable | Description | Default |
| --- | --- | --- |
| `SQLPROBE_API_KEY` | API key for OpenAI-compatible endpoint (falls back to `OPENAI_API_KEY`) | unset (offline mode) |
| `SQLPROBE_BASE_URL` | Base URL for `/chat/completions` (falls back to `OPENAI_BASE_URL`) | `https://api.openai.com/v1` |
| `SQLPROBE_MODEL` | Model identifier sent in chat completion requests | `gpt-4o-mini` |
| `SQLPROBE_DB` | Default database path for `sqlprobe ask` | unset |

Example with a local Ollama server:

```bash
export SQLPROBE_BASE_URL="http://localhost:11434/v1"
export SQLPROBE_API_KEY="ollama"
export SQLPROBE_MODEL="qwen2.5-coder:7b"
sqlprobe ask --db data/demo_warehouse.duckdb "Which department has the highest total project budget?"
```

## Safety Guarantees

1. **AST verification:** Every query is parsed with `sqlglot` in the target dialect (`sqlite` or `duckdb`). Multi-statement inputs, DDL, DML, transaction control, `PRAGMA`, `ATTACH`, `COPY`, and external file-reader table functions are refused before execution.
2. **Schema table binding:** Referenced base tables (excluding CTE aliases) are checked against introspected table names to catch hallucinated tables early.
3. **Read-only execution:** File-backed SQLite databases open with `mode=ro` plus a `sqlite3` read-only authorizer callback; DuckDB files open with `read_only=True`.

## Development

```bash
ruff check src tests scripts
pytest -v
```

See [CONTRIBUTING.md](CONTRIBUTING.md) for contributor guidelines and [ROADMAP.md](ROADMAP.md) for planned enhancements.

## License

Released under the [MIT License](LICENSE).
