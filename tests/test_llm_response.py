"""Tests for LLM response parsing and offline backend safety edges."""

from __future__ import annotations

import httpx
import pytest

from sqlprobe.llm import (
    HeuristicOfflineBackend,
    OpenAICompatibleBackend,
    _extract_chat_completion_content,
)
from sqlprobe.schema import introspect_schema


def test_extract_chat_completion_content_happy_path() -> None:
    data = {"choices": [{"message": {"content": "SELECT 1"}}]}
    assert _extract_chat_completion_content(data) == "SELECT 1"


def test_extract_chat_completion_content_rejects_error_payload() -> None:
    with pytest.raises(RuntimeError, match="provider error"):
        _extract_chat_completion_content({"error": {"message": "quota"}})


def test_extract_chat_completion_content_rejects_empty_choices() -> None:
    with pytest.raises(RuntimeError, match="choices"):
        _extract_chat_completion_content({"choices": []})


def test_extract_chat_completion_content_rejects_null_content() -> None:
    with pytest.raises(RuntimeError, match="null content"):
        _extract_chat_completion_content({"choices": [{"message": {"content": None}}]})


def test_extract_chat_completion_content_rejects_non_string_content() -> None:
    with pytest.raises(RuntimeError, match="must be str"):
        _extract_chat_completion_content({"choices": [{"message": {"content": 42}}]})


def test_extract_chat_completion_content_joins_text_parts_list() -> None:
    data = {
        "choices": [
            {
                "message": {
                    "content": [
                        {"type": "text", "text": "SELECT"},
                        {"type": "text", "text": " 1"},
                    ],
                },
            },
        ],
    }
    assert _extract_chat_completion_content(data) == "SELECT\n1"


def test_openai_backend_surfaces_malformed_json_shape(toy_sqlite_db) -> None:
    transport = httpx.MockTransport(
        lambda _request: httpx.Response(200, json={"choices": []}),
    )
    backend = OpenAICompatibleBackend(
        api_key="test-placeholder",
        base_url="https://mock.local/v1",
        model="mock-sql-model",
        client=httpx.Client(transport=transport),
    )
    schema = introspect_schema(toy_sqlite_db)
    with pytest.raises(RuntimeError, match="choices"):
        backend.generate(schema, "How many rows?", allow_ask_back=False)


def test_offline_backend_does_not_echo_destructive_intent(toy_sqlite_db) -> None:
    backend = HeuristicOfflineBackend()
    schema = introspect_schema(toy_sqlite_db)
    sql = backend.generate(schema, "drop table customers;")
    assert sql.strip() == ""
    assert "drop table" not in sql.lower()
