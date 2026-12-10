"""Command-line interface for sqlprobe (`ask`, `eval`, and `schema`)."""

from __future__ import annotations

import argparse
import os
import sys
from collections.abc import Sequence

from sqlprobe.agent import SQLProbeAgent
from sqlprobe.eval_harness import (
    export_failed_cases,
    load_dataset_samples,
    run_evaluation,
    write_eval_reports,
)
from sqlprobe.llm import resolve_backend
from sqlprobe.models import AgentTurn
from sqlprobe.schema import format_result_table, introspect_schema


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="sqlprobe",
        description="Text-to-SQL agent with ask-back clarifications and Spider/BIRD evaluation.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    # sqlprobe ask
    ask_p = sub.add_parser("ask", help="Translate a natural-language question into safe SQL.")
    ask_p.add_argument("question", help="Natural-language question to ask against the database.")
    ask_p.add_argument(
        "--db",
        "-d",
        default=os.environ.get("SQLPROBE_DB"),
        help="Path or URI to SQLite or DuckDB database (or set SQLPROBE_DB).",
    )
    ask_p.add_argument(
        "--dialect",
        choices=["sqlite", "duckdb"],
        default=None,
        help="Explicit SQL dialect (auto-detected from database file by default).",
    )
    ask_p.add_argument(
        "--clarify",
        "-c",
        default=None,
        help="Clarification text to resolve an ambiguous question.",
    )
    ask_p.add_argument(
        "--interactive",
        "-i",
        action="store_true",
        help="Prompt for clarification on stdin when ambiguity is detected.",
    )
    ask_p.add_argument(
        "--no-ask-back",
        action="store_true",
        help="Disable ambiguity detection and generate SQL immediately.",
    )
    ask_p.add_argument(
        "--no-execute",
        action="store_true",
        help="Validate and output SQL without running it against the database.",
    )
    ask_p.add_argument(
        "--offline",
        action="store_true",
        help="Use deterministic offline SQL backend without calling an LLM endpoint.",
    )
    ask_p.add_argument("--model", default=None, help="Model name for OpenAI-compatible API.")
    ask_p.add_argument("--base-url", default=None, help="Base URL for OpenAI-compatible API.")
    ask_p.add_argument("--json", action="store_true", help="Output structured AgentTurn JSON.")

    # sqlprobe eval
    eval_p = sub.add_parser("eval", help="Run Exact Match and Execution Accuracy evaluation.")
    eval_p.add_argument(
        "--dataset",
        default="spider-dev",
        help="Benchmark dataset identifier (spider-dev, bird-dev, or custom).",
    )
    eval_p.add_argument(
        "--limit",
        type=int,
        default=50,
        help="Maximum number of benchmark samples to evaluate (default: 50).",
    )
    eval_p.add_argument(
        "--data-dir",
        default=None,
        help="Directory holding dataset JSON and SQLite databases.",
    )
    eval_p.add_argument(
        "--samples",
        default=None,
        help="Explicit path to a Spider or BIRD JSON sample file.",
    )
    eval_p.add_argument(
        "--out-dir",
        default="reports",
        help="Directory where CSV and Markdown evaluation reports are written.",
    )
    eval_p.add_argument(
        "--offline",
        action="store_true",
        help="Use deterministic offline SQL backend for evaluation.",
    )
    eval_p.add_argument(
        "--ask-back",
        action="store_true",
        help="Enable ask-back ambiguity checks during batch evaluation.",
    )
    eval_p.add_argument("--model", default=None, help="Model name for OpenAI-compatible API.")
    eval_p.add_argument("--base-url", default=None, help="Base URL for OpenAI-compatible API.")
    eval_p.add_argument(
        "--export-failures",
        default=None,
        metavar="PATH",
        help="Write failed cases (JSONL) for human labeling.",
    )

    # sqlprobe schema
    schema_p = sub.add_parser("schema", help="Introspect and print a SQLite or DuckDB schema.")
    schema_p.add_argument("--db", "-d", required=True, help="Path to SQLite or DuckDB database.")
    schema_p.add_argument(
        "--dialect",
        choices=["sqlite", "duckdb"],
        default=None,
        help="Explicit SQL dialect.",
    )
    schema_p.add_argument("--json", action="store_true", help="Emit JSON schema representation.")

    return parser


def _print_turn(turn: AgentTurn, as_json: bool) -> int:
    if as_json:
        print(turn.model_dump_json(indent=2))
        return 0 if turn.status in ("ok", "needs_clarification") else 1

    if turn.status == "needs_clarification":
        print("Clarification needed before generating SQL:")
        for idx, q in enumerate(turn.clarifying_questions, start=1):
            print(f"  {idx}. {q}")
        return 0

    if turn.status == "refused":
        print(f"Refused unsafe SQL: {turn.error}", file=sys.stderr)
        if turn.sql:
            print(f"Candidate SQL: {turn.sql}", file=sys.stderr)
        return 2

    if turn.status == "error":
        print(f"Error: {turn.error}", file=sys.stderr)
        if turn.sql:
            print(f"Candidate SQL: {turn.sql}", file=sys.stderr)
        return 1

    print(f"SQL: {turn.sql}")
    if turn.result is not None:
        print(format_result_table(turn.result))
    return 0


def _cmd_ask(args: argparse.Namespace) -> int:
    if not args.db:
        print("Error: --db <path> (or SQLPROBE_DB) is required.", file=sys.stderr)
        return 2

    backend = resolve_backend(
        offline=args.offline,
        base_url=args.base_url,
        model=args.model,
    )
    agent = SQLProbeAgent(backend=backend, ask_back=not args.no_ask_back)
    schema = introspect_schema(args.db, dialect=args.dialect)

    turn = agent.ask(
        db=args.db,
        question=args.question,
        dialect=args.dialect,
        schema=schema,
        clarification=args.clarify,
        execute=not args.no_execute,
    )

    should_prompt = (
        turn.status == "needs_clarification"
        and args.clarify is None
        and not args.json
        and (args.interactive or sys.stdin.isatty())
    )
    if should_prompt:
        print("Clarification needed before generating SQL:")
        for idx, q in enumerate(turn.clarifying_questions, start=1):
            print(f"  {idx}. {q}")
        try:
            answer = input("Clarification> ").strip()
        except EOFError:
            answer = ""
        if answer:
            turn = agent.ask(
                db=args.db,
                question=args.question,
                dialect=args.dialect,
                schema=schema,
                clarification=answer,
                execute=not args.no_execute,
            )

    return _print_turn(turn, as_json=args.json)


def _cmd_eval(args: argparse.Namespace) -> int:
    samples = load_dataset_samples(
        dataset=args.dataset,
        limit=args.limit,
        data_dir=args.data_dir,
        samples_file=args.samples,
    )
    backend = resolve_backend(
        offline=args.offline,
        base_url=args.base_url,
        model=args.model,
    )
    summary = run_evaluation(
        samples=samples,
        backend=backend,
        dataset_name=args.dataset,
        ask_back=args.ask_back,
    )
    safe_prefix = args.dataset.replace("/", "_").replace(" ", "_")
    csv_path, md_path = write_eval_reports(
        summary=summary,
        out_dir=args.out_dir,
        prefix=safe_prefix,
    )
    if args.export_failures:
        failure_path = export_failed_cases(summary, args.export_failures)
        print(f"Failure export: {failure_path}")
    valid_pct = summary.valid_sql_rate * 100
    em_pct = summary.exact_match_rate * 100
    ex_pct = summary.exec_match_rate * 100
    print(
        f"Dataset: {summary.dataset} | Total: {summary.total} | "
        f"Valid SQL: {summary.valid_sql_count}/{summary.total} ({valid_pct:.1f}%) | "
        f"EM: {summary.exact_match_count}/{summary.total} ({em_pct:.1f}%) | "
        f"EX: {summary.exec_match_count}/{summary.total} ({ex_pct:.1f}%)"
    )
    print(f"CSV report: {csv_path}")
    print(f"Markdown report: {md_path}")
    return 0


def _cmd_schema(args: argparse.Namespace) -> int:
    schema = introspect_schema(args.db, dialect=args.dialect)
    if args.json:
        print(schema.model_dump_json(indent=2))
    else:
        print(schema.to_ddl_prompt(include_samples=True))
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)

    if args.command == "ask":
        return _cmd_ask(args)
    if args.command == "eval":
        return _cmd_eval(args)
    if args.command == "schema":
        return _cmd_schema(args)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
