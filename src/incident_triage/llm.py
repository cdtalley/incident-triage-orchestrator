"""Optional LLM provider adapter. Orchestrator never depends on live API keys."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any


class LLMProvider(ABC):
    """Pluggable LLM interface. Swap in OpenAI/Anthropic without touching the state machine."""

    @abstractmethod
    def complete(self, prompt: str, *, system: str | None = None, **kwargs: Any) -> str:
        raise NotImplementedError


class NullLLMProvider(LLMProvider):
    """Deterministic offline stub used by default."""

    def complete(self, prompt: str, *, system: str | None = None, **kwargs: Any) -> str:
        return "[offline-deterministic] No LLM provider configured. Specialist agents use rule-based analysis instead."


class EchoLLMProvider(LLMProvider):
    """Test double that echoes the prompt for adapter contract checks."""

    def complete(self, prompt: str, *, system: str | None = None, **kwargs: Any) -> str:
        prefix = f"{system}\n" if system else ""
        return f"{prefix}{prompt}"
