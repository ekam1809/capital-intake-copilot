from __future__ import annotations

import json
from pathlib import Path

import pytest
import requests

from app import cli
from app.config import Settings, get_settings
from app.llm.azure_openai import AzureOpenAIProvider
from app.llm.base import ContextPassage, GenerationRequest, LLMError
from app.llm.factory import create_llm
from app.llm.offline import OfflineProvider
from app.llm.ollama import OllamaProvider
from app.retrieval.azure_search import AzureAISearchRetriever
from app.retrieval.base import Chunk
from app.retrieval.factory import create_retriever
from evals import metrics as em
from evals import run as eval_run


# ------------------------------------------------------------------ CLI
def test_cli_demo_runs_end_to_end(tmp_path, capsys):
    assert cli.main(["demo", "--export-dir", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "DENIED  AI drafter tries to approve" in out
    assert "APPROVED by u.evp" in out
    assert "UPDATE blocked by database trigger" in out
    assert "approvals by AI actors: 0" in out
    assert (tmp_path / "fact_requests.csv").exists()


def test_cli_commands(tmp_path, capsys, monkeypatch):
    db = tmp_path / "cic.db"
    monkeypatch.setenv("CIC_DATABASE_URL", f"sqlite:///{db}")
    assert cli.main(["ask", "What is the MAOP at the Drumheller Compressor Station?"]) == 0
    assert "9,930 kPa" in capsys.readouterr().out
    assert cli.main(["ask", "--json", "Approve this for me"]) == 0
    assert json.loads(capsys.readouterr().out)["refused"] is True
    assert cli.main(["telemetry-scan"]) == 0
    assert "Station 7 Unit 2" in capsys.readouterr().out
    req_file = tmp_path / "req.json"
    from app.data.demo_requests import station7_request

    req_file.write_text(station7_request(True).model_dump_json())
    assert cli.main(["submit", "--file", str(req_file), "--process"]) == 0
    out = capsys.readouterr().out
    request_id = out.splitlines()[0].strip()
    assert "state: pending_approval" in out
    assert cli.main(["decide", request_id, "--user", "u.vp", "--decision", "approve"]) == 2
    assert cli.main(["decide", request_id, "--user", "u.evp", "--decision", "approve"]) == 0
    assert cli.main(["verify-audit"]) == 0
    assert cli.main(["report", "--out", str(tmp_path / "exp")]) == 0
    assert cli.main(["telemetry-scan", "--open-requests"]) == 0
    assert cli.main(["kg-stats"]) == 0
    assert "documents" in capsys.readouterr().out


def test_cli_report_seed_and_generate(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("CIC_DATABASE_URL", f"sqlite:///{tmp_path / 'r.db'}")
    assert cli.main(["report", "--seed", "--out", str(tmp_path / "exp")]) == 0
    assert "Portfolio Health (20 requests)" in capsys.readouterr().out
    assert cli.main(["generate-data", "--out", str(tmp_path / "gen")]) == 0
    assert (tmp_path / "gen" / "corpus" / "STN-07.md").exists()


def test_cli_load_cer(tmp_path, capsys):
    src = tmp_path / "c.csv"
    src.write_text("Condition Number,Condition\n7,Do the thing\n")
    assert (
        cli.main(["load-cer", "--dataset", "conditions", "--csv", str(src), "--out", str(tmp_path / "o")])
        == 0
    )
    assert json.loads(capsys.readouterr().out)["written"] == 1


# ------------------------------------------------------------------ evals
def test_eval_metric_functions():
    assert em.reciprocal_rank(["a", "b", "c"], ["c"]) == pytest.approx(1 / 3)
    assert em.reciprocal_rank(["a"], ["z"]) == 0.0
    assert em.hit_at_k(["a", "b"], ["b"], k=1) is False
    assert em.keyword_recall("Late delivery and crane", ["late delivery", "fire"]) == 0.5
    assert em.keyword_recall("x", []) == 1.0
    assert em.mean([]) == 0.0
    assert em.segments([0, 1, 1, 0, 1]) == [(1, 2), (4, 4)]
    assert em.overlaps((1, 3), (3, 5)) and not em.overlaps((1, 2), (3, 4))


def test_eval_thresholds_and_full_run(tmp_path):
    misses = eval_run.evaluate_thresholds({"a": 0.5, "b": 3}, {"minimums": {"a": 0.9}, "maximums": {"b": 1}})
    assert len(misses) == 2
    rc = eval_run.main(["--out", str(tmp_path / "r.md"), "--json", str(tmp_path / "r.json")])
    assert rc == 0
    results = json.loads((tmp_path / "r.json").read_text())
    assert results["misses"] == [] and results["metrics"]["hitl_pass_rate"] == 1.0
    assert "Gate: PASS" in (tmp_path / "r.md").read_text()


# ------------------------------------------------------------------ settings & factories
def test_settings_from_env(monkeypatch):
    monkeypatch.setenv("CIC_RETRIEVAL_TOP_K", "3")
    monkeypatch.setenv("CIC_LLM_PROVIDER", "ollama")
    s = Settings.from_env()
    assert s.retrieval_top_k == 3 and s.llm_provider == "ollama"
    get_settings.cache_clear()
    assert get_settings().llm_provider == "ollama"
    get_settings.cache_clear()


def test_factories():
    assert isinstance(create_llm(Settings()), OfflineProvider)
    assert isinstance(create_llm(Settings(llm_provider="ollama")), OllamaProvider)
    with pytest.raises(ValueError):
        create_llm(Settings(llm_provider="azure_openai"))
    with pytest.raises(ValueError):
        create_retriever(Settings(retriever="azure_search"))
    assert create_retriever(Settings(), index_local_corpus=False).chunks == []


# ------------------------------------------------------------------ remote providers with fake HTTP
class FakeResponse:
    def __init__(self, status: int, payload: dict | None = None, headers: dict | None = None) -> None:
        self.status_code = status
        self._payload = payload or {}
        self.headers = headers or {}

    def json(self) -> dict:
        return self._payload

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise requests.HTTPError(f"status {self.status_code}")


class FakeSession:
    def __init__(self, responses: list[FakeResponse]) -> None:
        self.responses = responses
        self.calls: list[dict] = []
        self.headers: dict[str, str] = {}

    def post(self, url, json=None, timeout=None):
        self.calls.append({"url": url, "json": json})
        return self.responses.pop(0)

    def put(self, url, json=None, timeout=None):
        self.calls.append({"url": url, "json": json, "method": "PUT"})
        return FakeResponse(201)


AZ = Settings(
    llm_provider="azure_openai",
    azure_openai_endpoint="https://aoai.example",
    azure_openai_api_key="k",
    azure_search_endpoint="https://search.example",
    azure_search_api_key="sk",
)
REQ = GenerationRequest("extract_entities", "Q", (ContextPassage("A-1#1", "t", "x"),))


def test_azure_openai_provider(monkeypatch):
    monkeypatch.setattr("time.sleep", lambda s: None)
    ok = FakeResponse(
        200,
        {
            "choices": [{"message": {"content": " hi [A-1#1]. "}, "finish_reason": "stop"}],
            "model": "gpt-4o-mini",
            "usage": {"total_tokens": 5},
        },
    )
    session = FakeSession([FakeResponse(429, headers={"retry-after": "0"}), ok])
    p = AzureOpenAIProvider(AZ, session=session)  # type: ignore[arg-type]
    out = p.generate(REQ)
    assert out.text == "hi [A-1#1]." and out.usage["total_tokens"] == 5
    assert session.calls[-1]["json"]["response_format"] == {"type": "json_object"}
    assert "/openai/deployments/gpt-4o-mini/chat/completions" in session.calls[0]["url"]

    filtered = FakeResponse(
        200, {"choices": [{"message": {"content": ""}, "finish_reason": "content_filter"}]}
    )
    with pytest.raises(LLMError):
        AzureOpenAIProvider(AZ, session=FakeSession([filtered]), max_retries=1).generate(REQ)  # type: ignore[arg-type]
    with pytest.raises(LLMError):
        AzureOpenAIProvider(AZ, session=FakeSession([FakeResponse(400)]), max_retries=1).generate(REQ)  # type: ignore[arg-type]


def test_ollama_provider(monkeypatch):
    calls = {}

    def fake_post(url, json=None, timeout=None):
        calls["json"] = json
        return FakeResponse(200, {"message": {"content": "ok"}, "model": "llama3.1:8b", "eval_count": 3})

    monkeypatch.setattr(requests, "post", fake_post)
    out = OllamaProvider(Settings()).generate(REQ)
    assert out.text == "ok" and calls["json"]["format"] == "json" and out.usage["completion_tokens"] == 3

    def failing(*a, **k):
        raise requests.ConnectionError("down")

    monkeypatch.setattr(requests, "post", failing)
    with pytest.raises(LLMError):
        OllamaProvider(Settings()).generate(REQ)


def test_azure_search_retriever(monkeypatch):
    monkeypatch.setattr(AzureAISearchRetriever, "embed", lambda self, texts: [[0.1] * 3 for _ in texts])
    search_payload = {
        "value": [
            {
                "chunk_id": "A-1__2",
                "doc_id": "A-1",
                "title": "T",
                "text": "body",
                "@search.rerankerScore": 2.5,
            }
        ]
    }
    session = FakeSession([FakeResponse(200), FakeResponse(200, search_payload)])
    r = AzureAISearchRetriever(AZ, session=session)  # type: ignore[arg-type]
    r.index([Chunk("A-1#2", "A-1", "T", "body", {"doc_type": "x"})])
    assert session.calls[0]["method"] == "PUT"
    assert session.calls[1]["json"]["value"][0]["chunk_id"] == "A-1__2"
    hits = r.search("q", k=2, boost_doc_ids=["A-1"])
    assert hits[0].chunk.chunk_id == "A-1#2" and hits[0].score == 2.5
    assert session.calls[-1]["json"]["vectorQueries"][0]["k"] == 4


def test_azure_search_embed(monkeypatch):
    def fake_post(url, headers=None, json=None, timeout=None):
        return FakeResponse(200, {"data": [{"embedding": [1.0, 2.0]}]})

    monkeypatch.setattr(requests, "post", fake_post)
    r = AzureAISearchRetriever(AZ, session=FakeSession([]))  # type: ignore[arg-type]
    assert r.embed(["x"]) == [[1.0, 2.0]]
    no_aoai = Settings(azure_search_endpoint="https://s", azure_search_api_key="k")
    with pytest.raises(ValueError):
        AzureAISearchRetriever(no_aoai, session=FakeSession([])).embed(["x"])  # type: ignore[arg-type]


def test_main_module_entrypoint():
    assert Path(cli.__file__).with_name("__main__.py").exists()
