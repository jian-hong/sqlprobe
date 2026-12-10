"""Schema-aware ambiguity heuristics and ask-back clarification logic."""

from __future__ import annotations

import re

from sqlprobe.models import AmbiguitySignal, AskBackResult, DatabaseSchema, TableSchema

_TOKEN_RE = re.compile(r"[a-z0-9_]+")
_RANKING_RE = re.compile(
    r"\b(top|best|worst|leading|most\s+popular|highest\s+performing|biggest)\b",
    re.IGNORECASE,
)
_VAGUE_TIME_RE = re.compile(
    r"\b(recent|recently|lately|current\s+period|this\s+period)\b",
    re.IGNORECASE,
)
_EXPLICIT_TIME_BOUND_RE = re.compile(
    r"(\b(?:19|20)\d{2}\b|\d{4}-\d{2}-\d{2}|\blast\s+\d+\s+(?:day|days|week|weeks|month|months|year|years)\b"
    r"|\bpast\s+\d+\s+(?:day|days|week|weeks|month|months|year|years)\b"
    r"|\bmost\s+recent\b|\bsince\s+\S+|\bafter\s+\d|\bbefore\s+\d)",
    re.IGNORECASE,
)
_EXPLICIT_METRIC_WORDS = {
    "count",
    "number",
    "many",
    "sum",
    "total",
    "avg",
    "average",
    "mean",
    "min",
    "minimum",
    "max",
    "maximum",
    "revenue",
    "spend",
    "spent",
    "sales",
    "oldest",
    "youngest",
    "heaviest",
    "lightest",
    "tallest",
    "shortest",
    "longest",
    "expensive",
    "cheapest",
}

_NUMERIC_TYPE_HINTS = (
    "INT",
    "REAL",
    "FLOA",
    "DOUB",
    "DEC",
    "NUM",
    "BIGINT",
    "SMALLINT",
    "HUGEINT",
)
_TEMPORAL_TYPE_HINTS = ("DATE", "TIME", "TIMESTAMP")
_GENERIC_ID_COLUMNS = {"id", "uuid", "rowid"}


def singularize(word: str) -> str:
    """Lightweight English singularization for matching table and column identifiers."""
    w = word.lower()
    if len(w) <= 3:
        return w
    if w.endswith("ies") and len(w) > 4:
        return w[:-3] + "y"
    if w.endswith("ses") or w.endswith("xes") or w.endswith("zes"):
        return w[:-2]
    if w.endswith("s") and not w.endswith("ss") and not w.endswith("us"):
        return w[:-1]
    return w


def tokenize(text: str) -> set[str]:
    raw_tokens = _TOKEN_RE.findall(text.lower())
    expanded: set[str] = set()
    for tok in raw_tokens:
        expanded.add(tok)
        expanded.add(singularize(tok))
    return expanded


def is_numeric_type(data_type: str) -> bool:
    upper = data_type.upper()
    return any(hint in upper for hint in _NUMERIC_TYPE_HINTS)


def is_temporal_column(col_name: str, data_type: str) -> bool:
    upper = data_type.upper()
    low = col_name.lower()
    if any(hint in upper for hint in _TEMPORAL_TYPE_HINTS):
        return True
    return low.endswith("_date") or low.endswith("_at") or low in {"date", "created", "updated"}


def _identifier_matches(ident: str, tokens: set[str], raw_lower: str) -> bool:
    low = ident.lower()
    if low in tokens or singularize(low) in tokens:
        return True
    if "_" in low:
        spaced = low.replace("_", " ")
        if spaced in raw_lower:
            return True
        parts = [p for p in low.split("_") if p not in {"id", "fk", "pk"}]
        if len(parts) >= 2 and all(p in tokens or singularize(p) in tokens for p in parts):
            return True
    return False


def find_mentioned_tables(schema: DatabaseSchema, text: str) -> list[TableSchema]:
    tokens = tokenize(text)
    raw_lower = text.lower()
    matched: list[TableSchema] = []
    for table in schema.tables:
        if _identifier_matches(table.name, tokens, raw_lower):
            matched.append(table)
    return matched


def _candidate_metric_columns(
    schema: DatabaseSchema,
    target_tables: list[TableSchema],
) -> list[str]:
    target_names = {t.name.lower() for t in target_tables}
    related_tables = list(target_tables)
    for tbl in schema.tables:
        if tbl.name.lower() in target_names:
            continue
        for fk in tbl.foreign_keys:
            if fk.ref_table.lower() in target_names:
                related_tables.append(tbl)
                break

    candidates: list[str] = []
    for tbl in related_tables:
        for col in tbl.columns:
            low = col.name.lower()
            if col.primary_key or low in _GENERIC_ID_COLUMNS or low.endswith("_id"):
                continue
            if is_numeric_type(col.data_type):
                candidates.append(f"{tbl.name}.{col.name}")
        if tbl.name.lower() not in target_names:
            candidates.append(f"COUNT(*) /* rows in {tbl.name} */")
    return candidates


def _any_metric_column_mentioned(
    schema: DatabaseSchema,
    tokens: set[str],
    raw_lower: str,
) -> bool:
    if tokens & _EXPLICIT_METRIC_WORDS:
        return True
    for tbl in schema.tables:
        for col in tbl.columns:
            low = col.name.lower()
            if col.primary_key or low in _GENERIC_ID_COLUMNS or low.endswith("_id"):
                continue
            if is_numeric_type(col.data_type) and _identifier_matches(col.name, tokens, raw_lower):
                return True
    return False


def combine_question_and_clarification(question: str, clarification: str | None) -> str:
    """Merge original question and user clarification into one unified query context."""
    if not clarification or not clarification.strip():
        return question.strip()
    return f"{question.strip()} (Clarification: {clarification.strip()})"


def detect_ambiguity(
    question: str,
    schema: DatabaseSchema,
    clarification: str | None = None,
) -> AskBackResult:
    """Detect whether a natural-language question requires ask-back clarification."""
    combined = combine_question_and_clarification(question, clarification)
    raw_lower = combined.lower()
    tokens = tokenize(combined)

    if not schema.tables:
        return AskBackResult(is_ambiguous=False)

    signals: list[AmbiguitySignal] = []
    mentioned_tables = find_mentioned_tables(schema, combined)

    # 1. Vague ranking / superlative ("top customers", "best products") with no metric specified
    if _RANKING_RE.search(combined) and not _any_metric_column_mentioned(schema, tokens, raw_lower):
        scope_tables = mentioned_tables or schema.tables
        metric_candidates = _candidate_metric_columns(schema, scope_tables)
        if len(metric_candidates) >= 2:
            examples = ", ".join(metric_candidates[:4])
            signals.append(
                AmbiguitySignal(
                    kind="vague_metric",
                    question=f"Which metric should define the ranking (for example: {examples})?",
                    candidates=metric_candidates,
                )
            )

    # 2. Vague temporal window ("recent orders", "sales lately") without explicit date cutoff
    if _VAGUE_TIME_RE.search(combined) and not _EXPLICIT_TIME_BOUND_RE.search(combined):
        temporal_cols: list[str] = []
        scope_tables = mentioned_tables or schema.tables
        for tbl in scope_tables:
            for col in tbl.columns:
                if is_temporal_column(col.name, col.data_type):
                    temporal_cols.append(f"{tbl.name}.{col.name}")
        if temporal_cols:
            col_ref = temporal_cols[0]
            signals.append(
                AmbiguitySignal(
                    kind="vague_timeframe",
                    question=(
                        f"What date range or cutoff defines 'recent' on {col_ref} "
                        "(for example: since 2026-01-01 or the most recent 10 rows)?"
                    ),
                    candidates=temporal_cols,
                )
            )

    # 3. Ambiguous shared column across multiple tables when no owning table is specified
    if not mentioned_tables and len(schema.tables) >= 2:
        col_owners: dict[str, list[str]] = {}
        for tbl in schema.tables:
            for col in tbl.columns:
                low = col.name.lower()
                if col.primary_key or low in _GENERIC_ID_COLUMNS or low.endswith("_id"):
                    continue
                col_owners.setdefault(low, []).append(f"{tbl.name}.{col.name}")

        for col_low, owners in sorted(col_owners.items()):
            if len(owners) >= 2 and _identifier_matches(col_low, tokens, raw_lower):
                qualified_mentioned = any(owner.lower() in raw_lower for owner in owners)
                if not qualified_mentioned:
                    joined_owners = ", ".join(owners)
                    signals.append(
                        AmbiguitySignal(
                            kind="ambiguous_column",
                            question=(
                                f"Column '{col_low}' exists in multiple tables ({joined_owners}). "
                                "Which table should be queried?"
                            ),
                            candidates=owners,
                        )
                    )

    # 4. Completely ungrounded request on a multi-table database ("show summary", "give report")
    if not signals and not mentioned_tables and len(schema.tables) >= 2:
        any_col_or_val = False
        for tbl in schema.tables:
            for col in tbl.columns:
                low = col.name.lower()
                if low not in _GENERIC_ID_COLUMNS and _identifier_matches(
                    col.name, tokens, raw_lower
                ):
                    any_col_or_val = True
                    break
                for sample in col.sample_values:
                    if sample and len(sample) >= 2 and sample.lower() in raw_lower:
                        any_col_or_val = True
                        break
            if any_col_or_val:
                break

        if not any_col_or_val:
            available = [t.name for t in schema.tables]
            signals.append(
                AmbiguitySignal(
                    kind="underspecified_target",
                    question=(
                        "Which table and fields would you like to query "
                        f"(available tables: {', '.join(available[:6])})?"
                    ),
                    candidates=available,
                )
            )

    return AskBackResult(
        is_ambiguous=bool(signals),
        signals=signals,
        questions=[sig.question for sig in signals],
    )
