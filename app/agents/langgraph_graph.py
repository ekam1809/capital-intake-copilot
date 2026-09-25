"""LangGraph version of the pipeline (same nodes, same routing).

Only imported when ``langgraph`` is installed; see :func:`app.agents.pipeline.build_pipeline`.
"""

from __future__ import annotations

from typing import Any

from langgraph.graph import END, StateGraph

from app.agents.nodes import route_after_guardrail, route_after_intake
from app.agents.orchestrator import build_nodes
from app.agents.state import PipelineState
from app.agents.toolkit import Toolkit


class LangGraphPipeline:
    """Wraps a compiled LangGraph ``StateGraph`` behind the same ``run`` interface."""

    def __init__(self, tk: Toolkit) -> None:
        graph = StateGraph(PipelineState)
        for name, node in build_nodes(tk).items():
            graph.add_node(name, node)
        graph.set_entry_point("intake")
        graph.add_conditional_edges("intake", route_after_intake, {"evidence": "evidence", "end": END})
        graph.add_edge("evidence", "scoring")
        graph.add_edge("scoring", "drafter")
        graph.add_edge("drafter", "guardrail")
        graph.add_conditional_edges("guardrail", route_after_guardrail, {"drafter": "drafter", "end": END})
        self.compiled = graph.compile()

    def run(self, state: PipelineState) -> PipelineState:
        result: Any = self.compiled.invoke(state, {"recursion_limit": 20})
        return result if isinstance(result, PipelineState) else PipelineState.model_validate(result)
