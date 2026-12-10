# Contributing to sqlprobe

Contributions, bug reports, and benchmark improvements are welcome.

## Development Setup

Clone the repository and install `sqlprobe` in editable mode with development dependencies (Python 3.11+):

```bash
git clone https://github.com/jian-hong/sqlprobe.git
cd sqlprobe
python -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
```

## Running Linter and Tests

Every pull request must pass Ruff linting and the pytest test suite cleanly without requiring paid GPUs or external API keys:

```bash
ruff check src tests scripts
pytest -v
```

To run the end-to-end Spider validation subset smoke test locally:

```bash
python scripts/download_spider_fixture.py --out-dir .sqlprobe_cache/spider-dev --limit 15
sqlprobe eval --dataset spider-dev --data-dir .sqlprobe_cache/spider-dev --limit 15 --offline
```

## Guidelines

1. **Safety first:** Never weaken the default read-only `sqlglot` safety gate or SQLite read-only authorizer. Any new dialect adapter must enforce read-only execution by default.
2. **No secrets or large datasets:** Never commit API keys, `.env` files, proprietary queries, or full Spider/BIRD `.sqlite` archives. Use lightweight fixtures or download helpers cached under `.sqlprobe_cache/`.
3. **Tests required:** Include unit or integration tests in `tests/` for every bug fix or new capability.
4. **ASCII formatting in docs:** Keep Markdown documentation clean ASCII (`-`, `--`, `->`) without em dashes.
5. **Backlog alignment:** Check open `enhancement` issues and `ROADMAP.md` before starting larger features.
