from collections.abc import Callable
from datetime import date
from uuid import uuid4

from langgraph.graph import END, START, StateGraph
from langsmith import tracing_context

from datapilot.agent.analysis import RetailQuestion
from datapilot.agent.nodes import AgentNodes
from datapilot.agent.state import AgentLimits, AgentState, AgentStatus
from datapilot.engine import Engine
from datapilot.knowledge import Retriever
from datapilot.llm.models import Model
from datapilot.semantic.evidence import VerifiedReport


def _after_initialize_or_tool(state: AgentState) -> str:
    return "model" if state["status"] == AgentStatus.RUNNING else END


def _after_model(state: AgentState) -> str:
    if state["status"] != AgentStatus.RUNNING:
        return END
    return "validate" if state["proposal"] is not None else "model"


def _after_validation(state: AgentState) -> str:
    return "tool" if state["status"] == AgentStatus.RUNNING else END


class QueryAgent:
    """Single-agent workflow bound to a trusted source, engine, and model."""

    def __init__(
        self,
        engine: Engine,
        model: Model,
        *,
        source_id: str,
        analysis_date: date | None = None,
        limits: AgentLimits | None = None,
        analysis: RetailQuestion | None = None,
        study_tool: Callable[[], VerifiedReport] | None = None,
        retriever: Retriever | None = None,
    ):
        self._source_id = source_id
        self._analysis_date = analysis_date.isoformat() if analysis_date else None
        self._limits = limits if limits is not None else AgentLimits()
        nodes = AgentNodes(engine, model, self._limits, analysis, study_tool, retriever)
        graph = StateGraph(AgentState)
        graph.add_node("initialize", nodes.initialize)
        graph.add_node("model", nodes.model)
        graph.add_node("validate", nodes.validate)
        graph.add_node("tool", nodes.tool)
        graph.add_edge(START, "initialize")
        graph.add_conditional_edges(
            "initialize", _after_initialize_or_tool, ["model", END]
        )
        graph.add_conditional_edges("model", _after_model, ["model", "validate", END])
        graph.add_conditional_edges("validate", _after_validation, ["tool", END])
        graph.add_conditional_edges("tool", _after_initialize_or_tool, ["model", END])
        self._graph = graph.compile()

    def run(self, question: str) -> AgentState:
        initial: AgentState = {
            "request_id": uuid4().hex,
            "question": question,
            "source_id": self._source_id,
            "analysis_date": self._analysis_date,
            "source_schema": None,
            "status": AgentStatus.RUNNING,
            "termination_reason": None,
            "error_code": None,
            "trace": (),
            "model_calls": 0,
            "tool_calls": 0,
            "sql_repairs": 0,
            "model_retries": 0,
            "usage": (),
            "proposal": None,
            "last_tool_call": None,
            "intent": None,
            "records": (),
            "references": (),
            "feedback": None,
            "claim": None,
            "repairs": (),
            "report": None,
            "knowledge": (),
        }
        # Graph state includes local data. Environment tracing must not export it.
        with tracing_context(enabled=False, parent=False):
            return self._graph.invoke(
                initial,
                config={"recursion_limit": 4 * self._limits.max_model_calls + 8},
            )
