"""Instrumentação do modo de avaliação (SYNCLAB_EVAL_MODE): só registra com a
flag ligada e não muda o resultado das funções instrumentadas."""
from __future__ import annotations

import sys
from typing import Any

import pytest

from app import eval_mode
from app.playbook_tools import resolver_agent


class _FakeResponse:
    status_code = 200
    text = ""

    def json(self) -> dict[str, Any]:
        return {
            "choices": [{"message": {"content": '{"candidates": []}'}}],
            "usage": {"prompt_tokens": 120, "completion_tokens": 30},
        }


class _FakeClient:
    def __init__(self, *args: Any, **kwargs: Any) -> None:
        pass

    def __enter__(self) -> "_FakeClient":
        return self

    def __exit__(self, *exc: Any) -> None:
        return None

    def post(self, *args: Any, **kwargs: Any) -> _FakeResponse:
        return _FakeResponse()


class _FakeHttpx:
    Client = _FakeClient


@pytest.fixture()
def fake_llm(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    monkeypatch.setitem(sys.modules, "openai", None)  # força o caminho httpx
    monkeypatch.setattr(resolver_agent, "httpx", _FakeHttpx)
    eval_mode.reset_llm_usage()


def test_flag_off_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SYNCLAB_EVAL_MODE", raising=False)
    assert eval_mode.is_eval_mode() is False
    monkeypatch.setenv("SYNCLAB_EVAL_MODE", "false")
    assert eval_mode.is_eval_mode() is False
    monkeypatch.setenv("SYNCLAB_EVAL_MODE", "true")
    assert eval_mode.is_eval_mode() is True


def test_llm_usage_not_recorded_without_flag(monkeypatch: pytest.MonkeyPatch, fake_llm: None) -> None:
    monkeypatch.delenv("SYNCLAB_EVAL_MODE", raising=False)
    provider = resolver_agent._LLM_PROVIDERS[0]
    content, err = resolver_agent._call_llm_provider(provider, "prompt")
    assert err is None and content == '{"candidates": []}'
    assert eval_mode.collect_llm_usage() == []


def test_llm_usage_recorded_with_flag(monkeypatch: pytest.MonkeyPatch, fake_llm: None) -> None:
    monkeypatch.setenv("SYNCLAB_EVAL_MODE", "true")
    provider = resolver_agent._LLM_PROVIDERS[0]
    content, err = resolver_agent._call_llm_provider(provider, "prompt")
    assert err is None and content == '{"candidates": []}'
    usage = eval_mode.collect_llm_usage()
    assert len(usage) == 1
    assert usage[0]["prompt_tokens"] == 120
    assert usage[0]["completion_tokens"] == 30
    assert eval_mode.collect_llm_usage() == []  # collect esvazia


def test_usage_from_payload_accepts_object_and_dict() -> None:
    class U:
        prompt_tokens = 5
        completion_tokens = 7

    assert eval_mode.usage_from_payload(U()) == (5, 7)
    assert eval_mode.usage_from_payload({"prompt_tokens": 1, "completion_tokens": 2}) == (1, 2)
    assert eval_mode.usage_from_payload(None) == (None, None)
