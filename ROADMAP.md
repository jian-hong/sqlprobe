# Roadmap

This roadmap tracks planned follow-up work beyond the `sqlprobe` v0.1 MVP. Each item maps 1:1 to a `label:enhancement` backlog issue (see `scripts/sync_backlog_issues.py`). Issues tagged `good first issue` or `help wanted` are the best entry points for new contributors.

## Evaluation and Benchmarks
1. **BIRD dataset adapter and soft-match metrics** - Add full BIRD folder auto-discovery, evidence prompt tuning, and soft-match / efficiency metrics alongside strict Execution Accuracy.
2. **Cost and latency dashboard for eval runs** - Record token counts, estimated API spend, and p50/p95 query generation latency in evaluation reports.
3. **Schema linking ablation study notebook** - Measure the impact of sample values, foreign keys, and table pruning on Spider and BIRD accuracy vs prompt token budget.
4. **Golden-set regression suite** - Maintain a deterministic 50+ query regression suite across joins, aggregations, ask-back edge cases, and safety adversarial inputs.
5. **Compare three models side-by-side on Spider** - Run multi-model evaluation matrices in a single command with unified Exact Match and Execution Accuracy comparison tables.
6. **Export wrong cases for human labeling** (`help wanted`, partly shipped via `--export-failures`) - Improve failure export categories and labeling UI.

## Engine, Dialects, and Accuracy
7. **Postgres dialect via sqlglot** - Add PostgreSQL schema introspection, `postgres` AST validation, and read-only session execution.
8. **Few-shot example store from past correct queries** (`good first issue`) - Index verified `(question, sql)` pairs and retrieve schema-matched few-shot examples dynamically.
9. **Self-consistency: generate N SQL, vote by execution result** - Sample multiple SQL candidates and select the majority execution result cluster.
10. **Manifest: bind which tables a session may read** - Restrict schema exposure and `sqlglot` table validation to an explicit table allowlist manifest.

## Interfaces, Packaging, and Documentation
11. **Streaming answer with evidence row citations** - Stream natural-language answers citing primary keys / row indices from query outputs.
12. **Gradio / Streamlit chat UI** - Interactive browser chat interface for schema exploration, ask-back turns, and SQL result inspection.
13. **Docker image with DuckDB sample warehouse** - Prebuilt container image bundling `sqlprobe` with a ready-to-query DuckDB analytics warehouse.
14. **MCP tool wrapping `sqlprobe ask`** - Expose `sqlprobe` schema introspection and ask-back querying as a stdio Model Context Protocol server.
15. **Paper-style README with method diagram** - Add an architecture diagram and reproducible benchmark comparison table across open-weight and hosted models.
