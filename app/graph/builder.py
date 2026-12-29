"""Build the diagnosis graph with fixed SOP steps and a dynamic evidence loop."""
from __future__ import annotations

import time

from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from app.graph.deps import Deps
from app.graph.state import AgentState
from app.graph.workflow import DiagnosisNodes
from app.graph.execution import deadline_for


def build_graph(deps: Deps, checkpointer=None):
    n = DiagnosisNodes(deps)
    g = StateGraph(AgentState)
    for name in ("classify_intent", "order_query", "fetch_order", "retrieve_sop", "fixed_steps",
                 "plan_evidence", "gather_evidence", "conclude", "ask_symptoms", "handoff",
                 "kb_answer", "report_request", "chitchat"):
        g.add_node(name, getattr(n, name))
    g.add_edge(START, "classify_intent")
    g.add_conditional_edges("classify_intent", lambda s: s["intent"], {
        "order_query": "order_query", "diagnose": "fetch_order", "kb_qa": "kb_answer",
        "generate_report": "report_request", "chitchat": "chitchat"})
    for leaf in ("order_query", "kb_answer", "report_request", "chitchat", "handoff"):
        g.add_edge(leaf, END)
    if checkpointer is not None:
        def wait_for_user(state):
            # This node is replayed on resume. Keep it free of side effects.
            message = interrupt({"reason": "need_more_info", "question": state["answer"]})
            message = str(message).strip()
            return {"resume_message": message, "user_text": message,
                    "symptom": (state.get("symptom") or "") + "；" + message,
                    "asked_symptoms": True, "answer": "", "outcome": "",
                    "guard_ok": False, "guard_reason": "", "plan_done": False,
                    "tool_rounds": 0, "conclusion_attempts": 0,
                    "deadline": time.time() + deps.settings.diagnosis_timeout_s}

        g.add_node("wait_for_user", wait_for_user)
        g.add_edge("ask_symptoms", "wait_for_user")
        g.add_edge("wait_for_user", "retrieve_sop")
    else:
        g.add_edge("ask_symptoms", END)
    g.add_conditional_edges("fetch_order", lambda s: "end" if s.get("finished") else "go",
                            {"end": END, "go": "retrieve_sop"})
    g.add_edge("retrieve_sop", "fixed_steps")
    g.add_edge("fixed_steps", "plan_evidence")
    g.add_conditional_edges("plan_evidence", lambda s: "conclude" if s.get("plan_done") else "gather",
                            {"conclude": "conclude", "gather": "gather_evidence"})
    g.add_edge("gather_evidence", "plan_evidence")

    def after_conclude(s):
        if s.get("guard_ok"):
            return "end"
        if (s.get("sop_config") and s.get("conclusion_attempts", 0) < 2
                and s.get("tool_rounds", 0) < deps.settings.max_tool_rounds
                and time.time() < deadline_for(s)):
            return "retry"
        return "handoff" if s.get("asked_symptoms") else "ask"

    g.add_conditional_edges("conclude", after_conclude,
                            {"end": END, "retry": "plan_evidence", "ask": "ask_symptoms", "handoff": "handoff"})
    return g.compile(checkpointer=checkpointer)
