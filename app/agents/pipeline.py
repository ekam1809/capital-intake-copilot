"""Pick the orchestrator: LangGraph when installed (unless disabled), else built-in."""

from __future__ import annotations

import importlib.util
import os
from typing import Protocol

from app.agents.orchestrator import build_builtin_graph
from app.agents.state import PipelineState
from app.agents.toolkit import Toolkit


class Pipeline(Protocol):
    def run(self, state: PipelineState) -> PipelineState: ...


def langgraph_available() -> bool:
    return importlib.util.find_spec("langgraph") is not None


def build_pipeline(tk: Toolkit, prefer_langgraph: bool | None = None) -> tuple[Pipeline, str]:
    """Return ``(pipeline, engine_name)``. ``CIC_ORCHESTRATOR=builtin`` forces the fallback."""
    if prefer_langgraph is None:
        prefer_langgraph = os.environ.get("CIC_ORCHESTRATOR", "auto") != "builtin"
    if prefer_langgraph and langgraph_available():
        from app.agents.langgraph_graph import LangGraphPipeline

        return LangGraphPipeline(tk), "langgraph"
    return build_builtin_graph(tk), "builtin"
