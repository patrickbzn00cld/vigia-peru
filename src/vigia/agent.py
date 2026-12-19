"""LangGraph agent: router -> tool-using analyst -> deterministic verification.

Graph::

    START -> route --(out_of_scope)--> refuse -> END
               |
               v
            analyst <-> tools        (bounded number of tool rounds)
               |
               v
            verify --(unsupported figures, retries left)--> analyst
               |
               v
            finalize -> END

The verification node is plain Python, not an LLM: every number and every OCDS id in
the draft answer must appear in the tool results gathered during the run. If a figure
cannot be backed after the retries, the answer is returned flagged as unverified,
never silently.

The model is injected, so tests drive the graph with a scripted fake model and no API
key. In production ``build_default_model`` returns Claude Haiku via langchain-anthropic.
"""

from __future__ import annotations

import json
import re
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Annotated, Any, Literal, Protocol, TypedDict

from langchain_core.messages import (
    AIMessage,
    AnyMessage,
    HumanMessage,
    SystemMessage,
    ToolMessage,
)
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages

from vigia import tools

DEFAULT_MODEL = "claude-haiku-5-5"
# US$ per million tokens (input, output), prompts up to 100K tokens. Check before relying on it.
PRICES_PER_MTOK = {
    "claude-haiku-5-5": (0.10, 0.50),
    "claude-sonnet-5-5": (2.00, 10.00),
}
MAX_TOOL_ROUNDS = 6
MAX_VERIFY_RETRIES = 1

ROUTER_PROMPT = """You classify questions for Vigía, an assistant over Peru's public
procurement data (OECE/SEACE, OCDS). Reply with exactly one word:
- data: the question can be answered from procurement processes, buyers, suppliers,
  awards, contracts, amounts or risk indicators.
- out_of_scope: anything else (opinions, other topics, requests to accuse people)."""

ANALYST_PROMPT = """You are Vigía, an analyst of Peru's public procurement data.
Rules:
1. Use the tools for every figure. Never state a number or id that is not in a tool result.
2. Cite the OCDS process id (ocid) for each process you mention.
3. Risk indicators are signals for human review, not proof. Never call anything fraud,
   corruption or illegal, and never make claims about individuals.
4. If the tools cannot answer, say so plainly.
5. Answer in the language of the question, briefly."""

OUT_OF_SCOPE_ANSWER = (
    "I can only answer questions about Peru's public procurement data "
    "(processes, buyers, suppliers, awards and risk indicators)."
)

OCID_RE = re.compile(r"\bocds-[A-Za-z0-9]+-[A-Za-z0-9-]+\b")
ID_RE = re.compile(r"\b[A-Za-z]+(?:-[A-Za-z0-9]+)+\b")
NUMBER_RE = re.compile(r"(?<![\w.])(\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)(%?)")


class ChatModel(Protocol):
    def bind_tools(self, tools: list[Any]) -> ChatModel: ...
    def invoke(self, messages: list[AnyMessage]) -> AIMessage: ...


class AgentState(TypedDict, total=False):
    question: str
    messages: Annotated[list[AnyMessage], add_messages]
    route: Literal["data", "out_of_scope"]
    tool_rounds: int
    verify_attempts: int
    evidence: list[str]
    draft: str
    issues: list[str]
    result: dict[str, Any]


# --------------------------------------------------------------------------- tools


TOOL_SPECS: list[dict[str, Any]] = [
    {
        "name": "find_parties",
        "description": "Find buyers or suppliers by part of their name or RUC; returns their "
        "party_id for the other tools.",
        "input_schema": {
            "type": "object",
            "properties": {
                "name": {"type": "string"},
                "role": {"type": "string", "enum": ["buyer", "supplier", "tenderer"]},
            },
            "required": ["name"],
        },
    },
    {
        "name": "search_processes",
        "description": "Search contracting processes with filters; returns total, items, "
        "next_offset.",
        "input_schema": {
            "type": "object",
            "properties": {
                "text": {"type": "string"},
                "buyer_id": {"type": "string"},
                "supplier_id": {"type": "string"},
                "procurement_method": {"type": "string"},
                "main_category": {"type": "string"},
                "min_tender_value": {"type": "number"},
                "max_tender_value": {"type": "number"},
                "single_bidder_only": {"type": "boolean"},
                "limit": {"type": "integer", "minimum": 1, "maximum": tools.MAX_LIMIT},
                "offset": {"type": "integer", "minimum": 0},
            },
        },
    },
    {
        "name": "get_process",
        "description": "Full detail of one process by ocid.",
        "input_schema": {
            "type": "object",
            "properties": {"ocid": {"type": "string"}},
            "required": ["ocid"],
        },
    },
    {
        "name": "supplier_profile",
        "description": "Awards won by a supplier by buyer, plus risk-indicator counts.",
        "input_schema": {
            "type": "object",
            "properties": {"party_id": {"type": "string"}},
            "required": ["party_id"],
        },
    },
    {
        "name": "buyer_profile",
        "description": "Concentration of a buyer's awards across suppliers.",
        "input_schema": {
            "type": "object",
            "properties": {"buyer_id": {"type": "string"}},
            "required": ["buyer_id"],
        },
    },
    {
        "name": "red_flag_scan",
        "description": "Deterministic risk indicators (signals for review, not accusations).",
        "input_schema": {
            "type": "object",
            "properties": {
                "indicators": {
                    "type": "array",
                    "items": {"type": "string", "enum": list(tools.red_flags.INDICATORS)},
                },
                "buyer_id": {"type": "string"},
                "limit": {"type": "integer", "minimum": 1, "maximum": tools.MAX_LIMIT},
                "offset": {"type": "integer", "minimum": 0},
            },
        },
    },
    {
        "name": "dataset_summary",
        "description": "Headline numbers of the loaded dataset.",
        "input_schema": {"type": "object", "properties": {}},
    },
]


def run_tool(conn: sqlite3.Connection, name: str, args: dict[str, Any]) -> str:
    """Execute one tool call and return its JSON result (or a JSON error)."""
    fn = tools.TOOLS.get(name)
    if fn is None:
        return json.dumps({"error": f"unknown tool: {name}"})
    try:
        return json.dumps(fn(conn, **args), ensure_ascii=False, sort_keys=True)
    except (tools.ToolInputError, TypeError) as exc:
        return json.dumps({"error": str(exc)})


# ---------------------------------------------------------------------- verification


def _to_float(token: str) -> float:
    return float(token.replace(",", ""))


def numbers_in(text: str) -> list[tuple[float, bool]]:
    """Numbers in free text as (value, is_percent). Ids such as ocids or RUCs are skipped."""
    cleaned = ID_RE.sub(" ", text)
    return [(_to_float(m.group(1)), m.group(2) == "%") for m in NUMBER_RE.finditer(cleaned)]


def _evidence_numbers(evidence: list[str]) -> set[float]:
    values: set[float] = set()
    for blob in evidence:
        for value, _ in numbers_in(blob):
            values.add(round(value, 2))
            if 0 < value <= 1:  # shares/ratios may be quoted as percentages
                values.add(round(value * 100, 2))
                values.add(round(value * 100, 1))
                values.add(float(round(value * 100)))
    return values


def verify_answer(answer: str, evidence: list[str], question: str = "") -> list[str]:
    """Return the list of unsupported claims in ``answer`` (empty list = verified)."""
    issues: list[str] = []
    joined = "\n".join(evidence)
    for ocid in sorted(set(OCID_RE.findall(answer))):
        if ocid not in joined:
            issues.append(f"ocid not found in tool results: {ocid}")
    supported = _evidence_numbers(evidence) | {v for v, _ in numbers_in(question)}
    for value, is_percent in numbers_in(answer):
        candidates = {round(value, 2), round(value, 1), float(round(value))}
        if not candidates & supported:
            issues.append(f"figure not found in tool results: {value:g}{'%' if is_percent else ''}")
    return issues


# ---------------------------------------------------------------------------- graph


@dataclass
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0
    by_model: dict[str, list[int]] = field(default_factory=dict)

    def add(self, model: str, message: AIMessage) -> None:
        meta = getattr(message, "usage_metadata", None) or {}
        i, o = int(meta.get("input_tokens", 0)), int(meta.get("output_tokens", 0))
        self.input_tokens += i
        self.output_tokens += o
        bucket = self.by_model.setdefault(model, [0, 0])
        bucket[0] += i
        bucket[1] += o

    def cost_usd(self) -> float:
        total = 0.0
        for model, (i, o) in self.by_model.items():
            pin, pout = PRICES_PER_MTOK.get(model, (0.0, 0.0))
            total += i / 1e6 * pin + o / 1e6 * pout
        return round(total, 6)


def build_graph(
    conn: sqlite3.Connection,
    model: ChatModel,
    router_model: ChatModel | None = None,
    model_name: str = DEFAULT_MODEL,
    usage: Usage | None = None,
):
    """Compile the agent graph over an open (read-only) connection."""
    usage = usage if usage is not None else Usage()
    analyst = model.bind_tools(TOOL_SPECS)
    router = router_model or model

    def route(state: AgentState) -> AgentState:
        reply = router.invoke([SystemMessage(ROUTER_PROMPT), HumanMessage(state["question"])])
        usage.add(model_name, reply)
        label = str(reply.content).strip().lower()
        return {"route": "out_of_scope" if "out_of_scope" in label else "data"}

    def refuse(state: AgentState) -> AgentState:
        return {
            "result": {
                "answer": OUT_OF_SCOPE_ANSWER,
                "route": "out_of_scope",
                "verified": True,
                "citations": [],
                "issues": [],
            }
        }

    def start_analysis(state: AgentState) -> AgentState:
        return {
            "messages": [SystemMessage(ANALYST_PROMPT), HumanMessage(state["question"])],
            "tool_rounds": 0,
            "verify_attempts": 0,
            "evidence": [],
        }

    def analyst_node(state: AgentState) -> AgentState:
        reply = analyst.invoke(state["messages"])
        usage.add(model_name, reply)
        out: AgentState = {"messages": [reply]}
        if not reply.tool_calls:
            out["draft"] = reply.text if hasattr(reply, "text") else str(reply.content)
        return out

    def tools_node(state: AgentState) -> AgentState:
        last = state["messages"][-1]
        results, evidence = [], list(state.get("evidence", []))
        for call in last.tool_calls:
            payload = run_tool(conn, call["name"], call.get("args") or {})
            evidence.append(payload)
            results.append(ToolMessage(content=payload, tool_call_id=call["id"]))
        return {
            "messages": results,
            "evidence": evidence,
            "tool_rounds": state.get("tool_rounds", 0) + 1,
        }

    def after_analyst(state: AgentState) -> str:
        last = state["messages"][-1]
        if getattr(last, "tool_calls", None) and state.get("tool_rounds", 0) < MAX_TOOL_ROUNDS:
            return "tools"
        return "verify"

    def verify(state: AgentState) -> AgentState:
        draft = state.get("draft") or ""
        issues = verify_answer(draft, state.get("evidence", []), state["question"])
        if not draft:
            issues = ["no final answer within the tool-call budget"]
        out: AgentState = {"issues": issues}
        if issues and state.get("verify_attempts", 0) < MAX_VERIFY_RETRIES:
            out["verify_attempts"] = state.get("verify_attempts", 0) + 1
            out["messages"] = [
                HumanMessage(
                    "Verification failed. These claims are not supported by the tool results:\n- "
                    + "\n- ".join(issues)
                    + "\nCall tools to support them, or remove them, and answer again."
                )
            ]
        return out

    def after_verify(state: AgentState) -> str:
        if state.get("issues") and state.get("messages", [None])[-1].type == "human":
            return "analyst"
        return "finalize"

    def finalize(state: AgentState) -> AgentState:
        draft = state.get("draft") or "I could not produce an answer from the available data."
        issues = state.get("issues", [])
        evidence = "\n".join(state.get("evidence", []))
        citations = sorted(o for o in set(OCID_RE.findall(draft)) if o in evidence)
        if issues:
            draft += "\n\n[Unverified: some figures could not be matched to the data.]"
        return {
            "result": {
                "answer": draft,
                "route": "data",
                "verified": not issues,
                "citations": citations,
                "issues": issues,
                "tool_rounds": state.get("tool_rounds", 0),
            }
        }

    graph = StateGraph(AgentState)
    graph.add_node("route", route)
    graph.add_node("refuse", refuse)
    graph.add_node("start_analysis", start_analysis)
    graph.add_node("analyst", analyst_node)
    graph.add_node("tools", tools_node)
    graph.add_node("verify", verify)
    graph.add_node("finalize", finalize)
    graph.add_edge(START, "route")
    graph.add_conditional_edges(
        "route",
        lambda s: "refuse" if s["route"] == "out_of_scope" else "start_analysis",
        ["refuse", "start_analysis"],
    )
    graph.add_edge("refuse", END)
    graph.add_edge("start_analysis", "analyst")
    graph.add_conditional_edges("analyst", after_analyst, ["tools", "verify"])
    graph.add_edge("tools", "analyst")
    graph.add_conditional_edges("verify", after_verify, ["analyst", "finalize"])
    graph.add_edge("finalize", END)
    return graph.compile()


def ask(
    conn: sqlite3.Connection,
    question: str,
    model: ChatModel,
    router_model: ChatModel | None = None,
    model_name: str = DEFAULT_MODEL,
) -> dict[str, Any]:
    """Answer one question. Returns answer, verification status, citations, usage and cost."""
    usage = Usage()
    app = build_graph(conn, model, router_model, model_name, usage)
    state = app.invoke({"question": question}, {"recursion_limit": 50})
    result = dict(state["result"])
    result["usage"] = {
        "input_tokens": usage.input_tokens,
        "output_tokens": usage.output_tokens,
        "cost_usd": usage.cost_usd(),
    }
    return result


def build_default_model(model_name: str = DEFAULT_MODEL) -> ChatModel:  # pragma: no cover
    """Claude via langchain-anthropic. Reads ANTHROPIC_API_KEY from the environment."""
    from langchain_anthropic import ChatAnthropic

    return ChatAnthropic(model=model_name, max_tokens=2048)


ModelFactory = Callable[[str], ChatModel]
