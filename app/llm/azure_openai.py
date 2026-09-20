"""Azure OpenAI chat-completions provider (REST, no SDK dependency)."""

from __future__ import annotations

import time

import requests

from app.config import Settings
from app.llm.base import GenerationRequest, GenerationResult, LLMError
from app.llm.prompts import build_messages


class AzureOpenAIProvider:
    name = "azure_openai"

    def __init__(
        self,
        settings: Settings,
        session: requests.Session | None = None,
        timeout: float = 60.0,
        max_retries: int = 3,
    ) -> None:
        if not (settings.azure_openai_endpoint and settings.azure_openai_api_key):
            raise ValueError("CIC_AZURE_OPENAI_ENDPOINT and CIC_AZURE_OPENAI_API_KEY are required")
        self.model = settings.azure_openai_chat_deployment
        self.url = (
            f"{settings.azure_openai_endpoint.rstrip('/')}/openai/deployments/{self.model}"
            f"/chat/completions?api-version={settings.azure_openai_api_version}"
        )
        self.http = session or requests.Session()
        self.http.headers.update({"api-key": settings.azure_openai_api_key})
        self.timeout = timeout
        self.max_retries = max_retries

    def generate(self, request: GenerationRequest) -> GenerationResult:
        body = {
            "messages": build_messages(request),
            "temperature": 0.0,
            "max_tokens": 700,
            "top_p": 1.0,
        }
        if request.task == "extract_entities":
            body["response_format"] = {"type": "json_object"}
        last_error: Exception | None = None
        for attempt in range(self.max_retries):
            try:
                resp = self.http.post(self.url, json=body, timeout=self.timeout)
                if resp.status_code in (429, 500, 502, 503, 504):
                    retry_after = float(resp.headers.get("retry-after", 2**attempt))
                    time.sleep(min(retry_after, 20))
                    continue
                resp.raise_for_status()
                data = resp.json()
                choice = data["choices"][0]
                if choice.get("finish_reason") == "content_filter":
                    raise LLMError("response blocked by Azure content filter")
                return GenerationResult(
                    text=choice["message"]["content"].strip(),
                    provider=self.name,
                    model=data.get("model", self.model),
                    prompt_fingerprint=request.fingerprint(),
                    usage=data.get("usage", {}),
                )
            except (requests.RequestException, KeyError, ValueError) as exc:
                last_error = exc
                time.sleep(min(2**attempt, 10))
        raise LLMError(f"Azure OpenAI call failed after {self.max_retries} attempts: {last_error}")
