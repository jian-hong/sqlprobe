# Contributing to sqlprobe

Thank you for helping improve sqlprobe. This project targets Python 3.11+ and keeps an offline path so CI never needs live LLM credentials.

## Development setup

```bash
git clone https://github.com/jian-hong/sqlprobe.git
cd sqlprobe
python -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
```

## Quality gates (match CI)

```bash
ruff check src tests scripts benchmarks
ruff format --check src tests scripts benchmarks
mypy src/sqlprobe
pytest -v --cov-fail-under=80
pytest tests/test_smoke_quickstart.py
python -m build
```

## Benchmarks and README numbers

Do not hand-edit performance metrics in the README benchmark table. Regenerate artifacts:

```bash
python benchmarks/run_measurements.py --spider-limit 50 --latency-runs 30
python benchmarks/render_charts.py
```

Restore `MEASURE_*` placeholders in the README benchmark table (token names match
`scripts/update_readme_benchmarks.py`) if the table already shows numeric values.
Then run:

```bash
python scripts/update_readme_benchmarks.py
```

The updater exits with an error when any placeholder is missing, so it cannot silently
no-op.

Commit `benchmarks/results/measurements.json`, `benchmarks/results/coverage.json`,
and `docs/images/spider_offline_metrics.png` together with README updates.

## Guidelines

1. Preserve read-only SQL safety by default.
2. Add tests for behavior changes (`tests/`).
3. Keep docs ASCII-only (no em dashes).
4. Author commits as **Jian Hong** (`112492415+jian-hong@users.noreply.github.com`).
5. Prefer `good first issue` and `help wanted` items from [ROADMAP.md](ROADMAP.md).

See [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md) and [SECURITY.md](SECURITY.md).