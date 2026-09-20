"""Ollama provider for local / on-prem deployments (no data leaves the network)."""

from __future__ import annotations

import requests

from app.config import Settings
from app.llm.base import GenerationRequest, GenerationResult, LLMError
from app.llm.prompts import build_messages


class OllamaProvider:
    name = "ollama"

    def __init__(self, settings: Settings, timeout: float = 120.0) -> None:
        self.model = settings.ollama_model
        self.url = f"{settings.ollama_host.rstrip('/')}/api/chat"
        self.timeout = timeout

    def generate(self, request: GenerationRequest) -> GenerationResult:
        body = {
            "model": self.model,
            "messages": build_messages(request),
            "stream": False,
            "options": {"temperature": 0, "num_predict": 700},
        }
        if request.task == "extract_entities":
            body["format"] = "json"
        try:
            resp = requests.post(self.url, json=body, timeout=self.timeout)
            resp.raise_for_status()
            data = resp.json()
        except (requests.RequestException, ValueError) as exc:
            raise LLMError(f"Ollama call failed: {exc}") from exc
        return GenerationResult(
            text=data["message"]["content"].strip(),
            provider=self.name,
            model=data.get("model", self.model),
            prompt_fingerprint=request.fingerprint(),
            usage={
                "prompt_tokens": data.get("prompt_eval_count", 0),
                "completion_tokens": data.get("eval_count", 0),
            },
        )
