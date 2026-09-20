"""Provider-neutral LLM interface.

Callers describe *what* they need (task, question, context passages) and providers turn
that into a model call. This keeps prompts in one place (:mod:`app.llm.prompts`) and
lets the deterministic offline provider implement the same contract without a model.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from typing import Literal, Protocol

Task = Literal["answer", "draft_section", "extract_entities"]


@dataclass(frozen=True)
class ContextPassage:
    chunk_id: str
    title: str
    text: str


@dataclass(frozen=True)
class GenerationRequest:
    task: Task
    question: str
    context: tuple[ContextPassage, ...] = ()
    instruction: str = ""
    max_sentences: int = 4
    strict: bool = False  # set on regeneration after a failed groundedness check

    def fingerprint(self) -> str:
        """Stable hash of the full request, stored in the audit log instead of the raw prompt."""
        payload = {
            "task": self.task,
            "question": self.question,
            "instruction": self.instruction,
            "context": [c.chunk_id for c in self.context],
            "strict": self.strict,
        }
        return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()[:16]


@dataclass
class GenerationResult:
    text: str
    provider: str
    model: str
    prompt_fingerprint: str
    usage: dict[str, int] = field(default_factory=dict)


class LLMProvider(Protocol):
    name: str
    model: str

    def generate(self, request: GenerationRequest) -> GenerationResult: ...


class LLMError(RuntimeError):
    """Raised when a remote provider call fails."""


INSUFFICIENT_EVIDENCE = "INSUFFICIENT_EVIDENCE"
