## Summary

What changed and why?

## Testing

- [ ] `ruff check` and `ruff format --check`
- [ ] `mypy src/sqlprobe`
- [ ] `pytest --cov-fail-under=80`
- [ ] README quickstart still passes (`tests/test_smoke_quickstart.py`) if commands changed

## Benchmarks / docs

- [ ] If README metrics changed, regenerated `benchmarks/results/measurements.json` via `benchmarks/run_measurements.py`
- [ ] No secrets, API keys, or private datasets committed