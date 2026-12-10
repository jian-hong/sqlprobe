"""LLM backends (OpenAI-compatible HTTP API and deterministic offline SQL synthesizer)."""

from __future__ import annotations

import os
import re
from collections import deque
from typing import Protocol, runtime_checkable

import httpx

from sqlprobe.askback import (
    combine_question_and_clarification,
    find_mentioned_tables,
    is_numeric_type,
    is_temporal_column,
    singularize,
    tokenize,
)
from sqlprobe.models import ColumnInfo, DatabaseSchema, TableSchema
from sqlprobe.safety import strip_sql_fences


def _extract_chat_completion_content(data: object) -> str:
    """Parse OpenAI-style chat/completions JSON without trusting response shape."""
    if not isinstance(data, dict):
        raise RuntimeError(f"LLM response was not a JSON object: {type(data).__name__}")
    if "error" in data:
        err = data["error"]
        raise RuntimeError(f"LLM provider error: {err!r}")
    choices = data.get("choices")
    if not isinstance(choices, list) or not choices:
        raise RuntimeError(f"LLM response missing non-empty 'choices': {data!r}")
    first = choices[0]
    if not isinstance(first, dict):
        raise RuntimeError(f"LLM response choices[0] was not an object: {first!r}")
    message = first.get("message")
    if not isinstance(message, dict):
        raise RuntimeError(f"LLM response missing message object: {first!r}")
    content = message.get("content")
    if content is None:
        raise RuntimeError(f"LLM response message has null content: {message!r}")
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        parts: list[str] = []
        for block in content:
            if isinstance(block, dict) and block.get("type") == "text":
                text_part = block.get("text")
                if isinstance(text_part, str) and text_part.strip():
                    parts.append(text_part.strip())
        if parts:
            return "\n".join(parts)
        raise RuntimeError(f"LLM response has no text parts in content list: {content!r}")
    raise RuntimeError(
        f"LLM response message content must be str or text parts list, got {type(content).__name__}"
    )


@runtime_checkable
class SQLGeneratorBackend(Protocol):
    """Protocol implemented by LLM and offline SQL generation backends."""

    def generate(
        self,
        schema: DatabaseSchema,
        question: str,
        clarification: str | None = None,
        evidence: str | None = None,
        allow_ask_back: bool = False,
    ) -> str:
        """Return either a SQL query or a 'CLARIFY: <question>' directive."""


SYSTEM_PROMPT_TEMPLATE = """You are sqlprobe, a precise Text-to-SQL assistant targeting {dialect}.
Rules:
1. Only output a single read-only SELECT (or WITH ... SELECT) query. Never emit DDL or DML.
2. Use only exact table and column names present in the provided schema.
{ask_back_rule}
4. Output raw SQL only with no explanation or commentary.
"""


class OpenAICompatibleBackend:
    """OpenAI-compatible `/chat/completions` client (OpenAI, Groq, Together, Ollama, Gemini)."""

    def __init__(
        self,
        api_key: str | None = None,
        base_url: str | None = None,
        model: str | None = None,
        timeout: float = 30.0,
        client: httpx.Client | None = None,
    ) -> None:
        self.api_key = (
            api_key or os.environ.get("SQLPROBE_API_KEY") or os.environ.get("OPENAI_API_KEY") or ""
        )
        raw_url = (
            base_url
            or os.environ.get("SQLPROBE_BASE_URL")
            or os.environ.get("OPENAI_BASE_URL")
            or "https://api.openai.com/v1"
        )
        self.base_url = raw_url.rstrip("/")
        self.model = model or os.environ.get("SQLPROBE_MODEL") or "gpt-4o-mini"
        self.timeout = timeout
        self._client = client

    def generate(
        self,
        schema: DatabaseSchema,
        question: str,
        clarification: str | None = None,
        evidence: str | None = None,
        allow_ask_back: bool = False,
    ) -> str:
        ask_rule = (
            "3. If critical information is genuinely ambiguous and no clarification was provided, "
            "respond with exactly: CLARIFY: <one concise clarifying question>."
            if allow_ask_back and not clarification
            else "3. Do not ask clarifying questions; produce your best valid SQL query."
        )
        system_prompt = SYSTEM_PROMPT_TEMPLATE.format(
            dialect=schema.dialect,
            ask_back_rule=ask_rule,
        )

        user_parts = [schema.to_ddl_prompt(include_samples=True), f"Question: {question.strip()}"]
        if evidence:
            user_parts.append(f"Domain evidence: {evidence.strip()}")
        if clarification:
            user_parts.append(f"User clarification: {clarification.strip()}")
        user_prompt = "\n\n".join(user_parts)

        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"

        payload = {
            "model": self.model,
            "temperature": 0.0,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }
        endpoint = f"{self.base_url}/chat/completions"
        if self._client is not None:
            response = self._client.post(endpoint, headers=headers, json=payload)
        else:
            with httpx.Client(timeout=self.timeout) as http:
                response = http.post(endpoint, headers=headers, json=payload)
        response.raise_for_status()
        data = response.json()
        content = _extract_chat_completion_content(data)
        if content.upper().startswith("CLARIFY:"):
            return content
        return strip_sql_fences(content)


_LIMIT_PATTERNS = [
    re.compile(r"\b(?:top|first|limit)\s+(\d+)\b", re.IGNORECASE),
    re.compile(r"\bmost\s+recent\s+(\d+)\b", re.IGNORECASE),
    re.compile(r"\b(\d+)\s+(?:highest|lowest|largest|smallest|oldest|youngest)\b", re.IGNORECASE),
]
_GT_RE = re.compile(
    r"(?:(?:greater|more|heavier|older|higher|larger|above|over)\s+than|>)\s*(-?\d+(?:\.\d+)?)",
    re.IGNORECASE,
)
_LT_RE = re.compile(
    r"(?:(?:less|fewer|lighter|younger|lower|smaller|below|under)\s+than|<)\s*(-?\d+(?:\.\d+)?)",
    re.IGNORECASE,
)
_GTE_RE = re.compile(r"(?:at\s+least|>=)\s*(-?\d+(?:\.\d+)?)", re.IGNORECASE)
_LTE_RE = re.compile(r"(?:at\s+most|<=)\s*(-?\d+(?:\.\d+)?)", re.IGNORECASE)
_SINCE_DATE_RE = re.compile(r"\b(?:since|after|from)\s+(\d{4}-\d{2}-\d{2})\b", re.IGNORECASE)
_UNSAFE_INTENT_RE = re.compile(
    r"^\s*(drop\s+table|delete\s+from|truncate\s+table|update\s+\w+\s+set|insert\s+into)\b",
    re.IGNORECASE,
)


def _col_mentioned(col: ColumnInfo, tokens: set[str], raw_lower: str) -> bool:
    low = col.name.lower()
    if low in tokens or singularize(low) in tokens:
        return True
    if "_" in low:
        spaced = low.replace("_", " ")
        if spaced in raw_lower:
            return True
        if low.endswith("_id"):
            return False
        parts = [p for p in low.split("_") if p not in {"id", "fk", "pk"}]
        if parts and all(p in tokens or singularize(p) in tokens for p in parts):
            return True
    return False


def _find_join_chain(
    schema: DatabaseSchema,
    required_tables: list[TableSchema],
) -> tuple[TableSchema, list[tuple[str, str, str, str]]]:
    """Find a primary table and FK join edges `(left_tbl, left_col, right_tbl, right_col)`."""
    base = required_tables[0]
    if len(required_tables) == 1:
        return base, []

    adj: dict[str, list[tuple[str, str, str]]] = {t.name: [] for t in schema.tables}
    by_lower = {t.name.lower(): t.name for t in schema.tables}
    for tbl in schema.tables:
        for fk in tbl.foreign_keys:
            ref_actual = by_lower.get(fk.ref_table.lower())
            if ref_actual:
                adj[tbl.name].append((fk.column, ref_actual, fk.ref_column))
                adj[ref_actual].append((fk.ref_column, tbl.name, fk.column))

    joined = {base.name}
    joins: list[tuple[str, str, str, str]] = []
    for target in required_tables[1:]:
        if target.name in joined:
            continue
        queue: deque[tuple[str, list[tuple[str, str, str, str]]]] = deque(
            [(start, []) for start in joined]
        )
        visited = set(joined)
        found_path: list[tuple[str, str, str, str]] | None = None
        while queue:
            curr, path = queue.popleft()
            for local_col, nxt_tbl, remote_col in adj.get(curr, []):
                if nxt_tbl in visited:
                    continue
                next_path = [*path, (curr, local_col, nxt_tbl, remote_col)]
                if nxt_tbl == target.name:
                    found_path = next_path
                    break
                visited.add(nxt_tbl)
                queue.append((nxt_tbl, next_path))
            if found_path is not None:
                break
        if found_path:
            for edge in found_path:
                if edge[2] not in joined:
                    joined.add(edge[2])
                    joins.append(edge)

    return base, joins


class HeuristicOfflineBackend:
    """Deterministic schema-grounded SQL synthesizer for offline CLI, demos, and CI."""

    def generate(
        self,
        schema: DatabaseSchema,
        question: str,
        clarification: str | None = None,
        evidence: str | None = None,
        allow_ask_back: bool = False,
    ) -> str:
        del allow_ask_back
        if _UNSAFE_INTENT_RE.search(question):
            return ""

        full_text = combine_question_and_clarification(question, clarification)
        if evidence:
            full_text = f"{full_text} {evidence}"
        raw_lower = full_text.lower()
        tokens = tokenize(full_text)

        if not schema.tables:
            return "SELECT 1"

        # 1. Identify candidate tables via table names, mentioned columns, or sample values
        mentioned_tables = find_mentioned_tables(schema, full_text)
        value_tables: list[TableSchema] = []
        col_tables: list[TableSchema] = []

        for tbl in schema.tables:
            for col in tbl.columns:
                if (
                    not col.primary_key
                    and col.name.lower() != "id"
                    and _col_mentioned(col, tokens, raw_lower)
                    and tbl not in col_tables
                ):
                    col_tables.append(tbl)
                for sample in col.sample_values:
                    if (
                        sample
                        and len(sample) >= 2
                        and not sample.isdigit()
                        and re.search(rf"\b{re.escape(sample.lower())}\b", raw_lower)
                        and tbl not in value_tables
                    ):
                        value_tables.append(tbl)

        chosen_tables: list[TableSchema] = []
        for candidate in [*mentioned_tables, *value_tables]:
            if candidate not in chosen_tables:
                chosen_tables.append(candidate)

        covered_cols = {c.name.lower() for tbl in chosen_tables for c in tbl.columns}
        for tbl in schema.tables:
            if tbl in chosen_tables:
                continue
            has_uncovered_col = any(
                not col.primary_key
                and col.name.lower() != "id"
                and col.name.lower() not in covered_cols
                and _col_mentioned(col, tokens, raw_lower)
                for col in tbl.columns
            )
            if has_uncovered_col:
                chosen_tables.append(tbl)
                covered_cols.update(c.name.lower() for c in tbl.columns)

        if not chosen_tables:
            chosen_tables = list(col_tables[:1]) or [schema.tables[0]]

        base_table, join_edges = _find_join_chain(schema, chosen_tables)
        active_table_names = [base_table.name, *[edge[2] for edge in join_edges]]
        active_tables = [t for name in active_table_names if (t := schema.get_table(name))]
        qualify = len(active_tables) > 1

        def fmt_col(tbl: TableSchema, col_name: str) -> str:
            return f"{tbl.name}.{col_name}" if qualify else col_name

        # 2. Identify numeric, temporal, and display columns across active tables
        numeric_cols: list[tuple[TableSchema, ColumnInfo]] = []
        temporal_cols: list[tuple[TableSchema, ColumnInfo]] = []
        mentioned_cols: list[tuple[TableSchema, ColumnInfo]] = []

        for tbl in active_tables:
            for col in tbl.columns:
                low = col.name.lower()
                is_fk = any(fk.column.lower() == low for fk in tbl.foreign_keys)
                if not col.primary_key and not is_fk and low != "id" and not low.endswith("_id"):
                    if is_numeric_type(col.data_type):
                        numeric_cols.append((tbl, col))
                    if is_temporal_column(col.name, col.data_type):
                        temporal_cols.append((tbl, col))
                if _col_mentioned(col, tokens, raw_lower):
                    mentioned_cols.append((tbl, col))

        # Pick best target numeric column when aggregations or numeric filters are requested
        target_num: tuple[TableSchema, ColumnInfo] | None = None
        numeric_set = {(t.name, c.name) for t, c in numeric_cols}
        for tbl, col in mentioned_cols:
            if (tbl.name, col.name) in numeric_set and col.name.lower() in raw_lower:
                target_num = (tbl, col)
                break
        if target_num is None:
            for tbl, col in mentioned_cols:
                if (tbl.name, col.name) in numeric_set:
                    target_num = (tbl, col)
                    break
        if target_num is None and ("revenue" in tokens or "spend" in tokens or "sales" in tokens):
            for tbl, col in numeric_cols:
                if any(k in col.name.lower() for k in ("amount", "total", "price", "revenue")):
                    target_num = (tbl, col)
                    break
        if target_num is None and numeric_cols:
            target_num = numeric_cols[0]

        # 3. Build WHERE predicates
        where_clauses: list[str] = []
        for tbl in active_tables:
            for col in tbl.columns:
                if is_numeric_type(col.data_type):
                    continue
                for sample in col.sample_values:
                    if (
                        sample
                        and len(sample) >= 2
                        and re.search(rf"\b{re.escape(sample.lower())}\b", raw_lower)
                    ):
                        escaped = sample.replace("'", "''")
                        clause = f"{fmt_col(tbl, col.name)} = '{escaped}'"
                        if clause not in where_clauses:
                            where_clauses.append(clause)
                        break

        if target_num is not None:
            num_expr = fmt_col(target_num[0], target_num[1].name)
            if m_gte := _GTE_RE.search(full_text):
                where_clauses.append(f"{num_expr} >= {m_gte.group(1)}")
            elif m_lte := _LTE_RE.search(full_text):
                where_clauses.append(f"{num_expr} <= {m_lte.group(1)}")
            elif m_gt := _GT_RE.search(full_text):
                where_clauses.append(f"{num_expr} > {m_gt.group(1)}")
            elif m_lt := _LT_RE.search(full_text):
                where_clauses.append(f"{num_expr} < {m_lt.group(1)}")

        if temporal_cols and (m_since := _SINCE_DATE_RE.search(full_text)):
            t_expr = fmt_col(temporal_cols[0][0], temporal_cols[0][1].name)
            where_clauses.append(f"{t_expr} >= '{m_since.group(1)}'")

        # 4. Determine aggregations and GROUP BY
        wants_count = bool(re.search(r"\b(how\s+many|number\s+of|count)\b", raw_lower))
        wants_sum = bool(
            re.search(r"\b(sum|revenue|spend|spent)\b|\btotal\s+(?!number\b)", raw_lower)
        )
        wants_avg = bool(re.search(r"\b(average|avg|mean)\b", raw_lower))
        wants_min = bool(re.search(r"\b(minimum|min)\b", raw_lower))
        wants_max = bool(re.search(r"\b(maximum|max)\b", raw_lower))
        wants_distinct = bool(re.search(r"\b(distinct|different|unique)\b", raw_lower))

        each_col_match: tuple[TableSchema, ColumnInfo] | None = None
        each_pat = r"\b(?:each|per|grouped\s+by)\s+([a-z0-9_]+(?:\s+[a-z0-9_]+)?)"
        if m_each := re.search(each_pat, raw_lower):
            phrase = m_each.group(1)
            phrase_tokens = tokenize(phrase)
            for tbl in active_tables:
                for col in tbl.columns:
                    if not col.primary_key and _col_mentioned(col, phrase_tokens, phrase):
                        each_col_match = (tbl, col)
                        break
                if each_col_match is not None:
                    break

        has_group_signal = bool(
            each_col_match is not None
            or re.search(r"\b(each|per|grouped\s+by)\b", raw_lower)
            or (qualify and (wants_sum or wants_count or wants_avg))
        )

        agg_exprs: list[tuple[str, str]] = []
        if wants_avg and target_num is not None:
            c = fmt_col(target_num[0], target_num[1].name)
            agg_exprs.append((f"AVG({c})", f"avg_{target_num[1].name}"))
        if wants_min and target_num is not None:
            c = fmt_col(target_num[0], target_num[1].name)
            agg_exprs.append((f"MIN({c})", f"min_{target_num[1].name}"))
        if wants_max and target_num is not None:
            c = fmt_col(target_num[0], target_num[1].name)
            agg_exprs.append((f"MAX({c})", f"max_{target_num[1].name}"))
        if wants_sum and target_num is not None:
            c = fmt_col(target_num[0], target_num[1].name)
            col_n = target_num[1].name
            sum_alias = col_n if col_n.lower().startswith("total_") else f"total_{col_n}"
            agg_exprs.append((f"SUM({c})", sum_alias))
        explicit_cnt = bool(re.search(r"\b(count|number\s+of|how\s+many)\b", raw_lower))
        if wants_count and (not wants_sum or explicit_cnt):
            if wants_distinct and mentioned_cols:
                dc = fmt_col(mentioned_cols[0][0], mentioned_cols[0][1].name)
                agg_exprs.append((f"COUNT(DISTINCT {dc})", "distinct_count"))
            else:
                agg_exprs.append(("COUNT(*)", "total_count"))

        select_items: list[str] = []
        group_by_items: list[str] = []
        order_by_clause: str | None = None

        if agg_exprs and has_group_signal:
            if each_col_match is not None:
                grp_tbl, grp_col = each_col_match
                lbl_expr = fmt_col(grp_tbl, grp_col.name)
                select_items.append(lbl_expr)
                group_by_items.append(lbl_expr)
            else:
                label_col = next(
                    (
                        c
                        for c in base_table.columns
                        if not c.primary_key and not is_numeric_type(c.data_type)
                    ),
                    base_table.columns[0],
                )
                pk_col = next((c for c in base_table.columns if c.primary_key), None)
                lbl_expr = fmt_col(base_table, label_col.name)
                select_items.append(lbl_expr)
                if pk_col and pk_col.name != label_col.name and qualify:
                    group_by_items.append(fmt_col(base_table, pk_col.name))
                group_by_items.append(lbl_expr)
            for expr, alias in agg_exprs:
                select_items.append(f"{expr} AS {alias}")
            if re.search(r"\b(top|most|least|highest|lowest|best|worst|order|sort)\b", raw_lower):
                primary_alias = agg_exprs[0][1]
                asc_match = re.search(r"\b(lowest|worst|least|ascending)\b", raw_lower)
                direction = "ASC" if asc_match else "DESC"
                order_by_clause = f"{primary_alias} {direction}"
        elif agg_exprs:
            select_items = [expr for expr, _ in agg_exprs]
        else:
            non_pk_mentioned = [
                (t, c) for t, c in mentioned_cols if not (c.primary_key and len(mentioned_cols) > 1)
            ]
            if non_pk_mentioned:
                seen_cols: set[str] = set()
                for tbl, col in non_pk_mentioned:
                    rendered = fmt_col(tbl, col.name)
                    if rendered not in seen_cols:
                        seen_cols.add(rendered)
                        select_items.append(rendered)
            else:
                select_items = [f"{base_table.name}.*" if qualify else "*"]

        # 5. ORDER BY & LIMIT for non-grouped queries
        limit_val: int | None = None
        for pat in _LIMIT_PATTERNS:
            if m_lim := pat.search(full_text):
                limit_val = int(m_lim.group(1))
                break

        if order_by_clause is None and not (agg_exprs and not has_group_signal):
            if re.search(r"\b(oldest\s+to\s+(?:the\s+)?youngest)\b", raw_lower) and target_num:
                order_by_clause = f"{fmt_col(target_num[0], target_num[1].name)} DESC"
            elif re.search(r"\b(youngest\s+to\s+(?:the\s+)?oldest)\b", raw_lower) and target_num:
                order_by_clause = f"{fmt_col(target_num[0], target_num[1].name)} ASC"
            elif re.search(r"\b(most\s+recent|latest|newest)\b", raw_lower) and temporal_cols:
                order_by_clause = f"{fmt_col(temporal_cols[0][0], temporal_cols[0][1].name)} DESC"
                if limit_val is None and "latest" in tokens:
                    limit_val = 1
            elif (
                re.search(
                    r"\b(order(?:ed)?\s+by|sort(?:ed)?\s+by|top|highest|lowest|largest|smallest|heaviest|oldest|youngest)\b",
                    raw_lower,
                )
                and target_num is not None
            ):
                desc = bool(
                    re.search(
                        r"\b(desc|descending|top|highest|largest|heaviest|oldest|most)\b",
                        raw_lower,
                    )
                )
                direction = "DESC" if desc else "ASC"
                order_by_clause = f"{fmt_col(target_num[0], target_num[1].name)} {direction}"
                if limit_val is None and re.search(
                    r"\b(which|what|who)\b.*\b(highest|lowest|largest|smallest|heaviest|oldest|youngest)\b",
                    raw_lower,
                ):
                    limit_val = 1

        distinct_kw = "DISTINCT " if (wants_distinct and not agg_exprs) else ""
        sql_parts = [f"SELECT {distinct_kw}{', '.join(select_items)} FROM {base_table.name}"]
        for left_tbl, left_col, right_tbl, right_col in join_edges:
            sql_parts.append(f"JOIN {right_tbl} ON {left_tbl}.{left_col} = {right_tbl}.{right_col}")
        if where_clauses:
            sql_parts.append("WHERE " + " AND ".join(where_clauses))
        if group_by_items:
            sql_parts.append("GROUP BY " + ", ".join(group_by_items))
        if order_by_clause:
            sql_parts.append(f"ORDER BY {order_by_clause}")
        if limit_val is not None:
            sql_parts.append(f"LIMIT {limit_val}")

        return " ".join(sql_parts)


def resolve_backend(
    offline: bool = False,
    api_key: str | None = None,
    base_url: str | None = None,
    model: str | None = None,
) -> SQLGeneratorBackend:
    """Select OpenAICompatibleBackend when configured, or HeuristicOfflineBackend otherwise."""
    if offline:
        return HeuristicOfflineBackend()
    effective_key = (
        api_key or os.environ.get("SQLPROBE_API_KEY") or os.environ.get("OPENAI_API_KEY")
    )
    effective_url = (
        base_url or os.environ.get("SQLPROBE_BASE_URL") or os.environ.get("OPENAI_BASE_URL")
    )
    if effective_key or effective_url:
        return OpenAICompatibleBackend(
            api_key=effective_key,
            base_url=effective_url,
            model=model,
        )
    return HeuristicOfflineBackend()
