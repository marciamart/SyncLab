"""Modo de avaliação (TCC, `evaluation/`): instrumentação extra que só existe
com `SYNCLAB_EVAL_MODE=true`.

Regra do protocolo de avaliação: nada aqui pode mudar o comportamento de
produção. Com a flag desligada (padrão) as funções de registro não fazem nada.
"""
from __future__ import annotations

import os
import threading
from typing import Any, Optional

_TRUTHY = {"1", "true", "yes", "on", "sim"}

_LLM_USAGE: list[dict[str, Any]] = []
_LOCK = threading.Lock()


def is_eval_mode() -> bool:
    return (os.getenv("SYNCLAB_EVAL_MODE") or "").strip().strip('"').lower() in _TRUTHY


def record_llm_usage(
    provider: str, model: str, prompt_tokens: Optional[int], completion_tokens: Optional[int]
) -> None:
    """Guarda o consumo de tokens de uma chamada ao LLM (só em modo de avaliação)."""
    if not is_eval_mode():
        return
    with _LOCK:
        _LLM_USAGE.append(
            {
                "provider": provider,
                "model": model,
                "prompt_tokens": prompt_tokens,
                "completion_tokens": completion_tokens,
            }
        )


def usage_from_payload(usage: Any) -> tuple[Optional[int], Optional[int]]:
    """Aceita o objeto `usage` do SDK openai ou o dict da resposta HTTP."""
    if usage is None:
        return None, None
    if isinstance(usage, dict):
        return usage.get("prompt_tokens"), usage.get("completion_tokens")
    return getattr(usage, "prompt_tokens", None), getattr(usage, "completion_tokens", None)


def reset_llm_usage() -> None:
    with _LOCK:
        _LLM_USAGE.clear()


def collect_llm_usage() -> list[dict[str, Any]]:
    """Devolve (e esvazia) as chamadas registradas desde o último reset."""
    with _LOCK:
        items = list(_LLM_USAGE)
        _LLM_USAGE.clear()
    return items
