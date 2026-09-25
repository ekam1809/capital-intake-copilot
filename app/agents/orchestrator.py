"""Built-in graph orchestrator with the same nodes and edges as the LangGraph graph.

Used automatically when LangGraph is not installed (and in tests, for determinism).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

from app.agents.nodes import (
    Node,
    make_drafter_node,
    make_evidence_node,
    make_guardrail_node,
    make_intake_node,
    make_scoring_node,
    route_after_guardrail,
    route_after_intake,
)
from app.agents.state import PipelineState
from app.agents.toolkit import Toolkit

END = "end"
Router = Callable[[PipelineState], str]


@dataclass
class Graph:
    """Minimal directed graph: nodes, static edges and conditional routers."""

    entry: str
    nodes: dict[str, Node] = field(default_factory=dict)
    edges: dict[str, str] = field(default_factory=dict)
    routers: dict[str, Router] = field(default_factory=dict)
    max_steps: int = 20

    def run(self, state: PipelineState) -> PipelineState:
        current = self.entry
        for _ in range(self.max_steps):
            if current == END:
                return state
            updates = self.nodes[current](state)
            state = state.model_copy(update=updates)
            current = (
                self.routers[current](state) if current in self.routers else self.edges.get(current, END)
            )
        raise RuntimeError("orchestrator exceeded max_steps (possible routing loop)")


NODE_ORDER = ("intake", "evidence", "scoring", "drafter", "guardrail")


def build_nodes(tk: Toolkit) -> dict[str, Node]:
    return {
        "intake": make_intake_node(tk),
        "evidence": make_evidence_node(tk),
        "scoring": make_scoring_node(tk),
        "drafter": make_drafter_node(tk),
        "guardrail": make_guardrail_node(tk),
    }


def build_builtin_graph(tk: Toolkit) -> Graph:
    return Graph(
        entry="intake",
        nodes=build_nodes(tk),
        edges={"evidence": "scoring", "scoring": "drafter", "drafter": "guardrail"},
        routers={"intake": route_after_intake, "guardrail": route_after_guardrail},
    )
