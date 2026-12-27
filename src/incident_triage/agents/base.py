"""Shared agent protocol."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any

from incident_triage.llm import LLMProvider, NullLLMProvider
from incident_triage.models import AgentFinding, IncidentBundle


class SpecialistAgent(ABC):
    name: str

    def __init__(self, llm: LLMProvider | None = None) -> None:
        self.llm = llm or NullLLMProvider()

    @abstractmethod
    def analyze(self, bundle: IncidentBundle, context: dict[str, Any] | None = None) -> AgentFinding:
        raise NotImplementedError
