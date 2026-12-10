# Changelog

All notable changes to this project are documented in this file.

## [0.1.0] - 2026-12-10

### Added

- Schema introspection for SQLite and DuckDB with sample values and DDL rendering.
- Ask-back ambiguity detection before SQL generation.
- sqlglot-based read-only SQL safety gate.
- OpenAI-compatible LLM backend and deterministic offline SQL synthesizer.
- Spider/BIRD evaluation harness with CSV and Markdown reporting.
- CLI commands: `sqlprobe ask`, `sqlprobe eval`, `sqlprobe schema`.
- `--export-failures` JSONL export for human labeling of eval mistakes.
- Reproducible benchmark scripts under `benchmarks/` with committed result artifacts.
- GitHub Actions CI: Ruff lint/format, Mypy, pytest with >=80% coverage, README quickstart smoke test.
- Documentation: CONTRIBUTING, CODE_OF_CONDUCT, SECURITY, issue/PR templates, ROADMAP.

[0.1.0]: https://github.com/jian-hong/sqlprobe/releases/tag/v0.1.0