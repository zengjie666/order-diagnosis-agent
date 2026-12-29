"""Build the diagnosis graph with fixed SOP steps and a dynamic evidence loop."""
from __future__ import annotations

import time

from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from app.graph.deps import Deps
from app.graph.state import AgentState
from app.graph.workflow import DiagnosisNodes
from app.graph.execution import deadline_for
from app.diagnosis.progress import emit

STEP_LABELS = {
    "classify_intent": "识别问题类型", "order_query": "查询订单信息",
    "fetch_order": "读取订单信息", "retrieve_sop": "匹配排查 SOP",
    "fixed_steps": "执行 SOP 检查", "plan_evidence": "确定取证步骤",
    "gather_evidence": "收集诊断证据", "conclude": "复核证据并生成结论",
    "ask_symptoms": "整理需要补充的信息", "handoff": "整理人工交接信息",
    "kb_answer": "检索知识库并回答", "report_request": "准备报告任务", "chitchat": "准备回复",
}


def traced_node(name, node):
    async def run(state):
        task_id = state.get("task_id")
        label = STEP_LABELS[name]
        emit(task_id, {"type": "step", "name": name, "label": label, "status": "running"})
        try:
            update = await node(state)
        except Exception:
            emit(task_id, {"type": "step", "name": name, "label": label, "status": "failed"})
            raise
        detail = ""
        if name == "retrieve_sop":
            detail = "已匹配场景" if update.get("sop_config") else "未匹配到适用场景"
        elif name == "plan_evidence" and update.get("termination_reason") == "planning_unavailable":
            detail = "模型规划暂不可用，继续检查已有证据"
        elif name == "conclude":
            detail = "证据复核通过" if update.get("guard_ok") else "现有证据不足以确认结论"
        emit(task_id, {"type": "step", "name": name, "label": label, "status": "done", "detail": detail})
        return update
    return run


def build_graph(deps: Deps, checkpointer=None):
    n = DiagnosisNodes(deps)
    g = StateGraph(AgentState)
    for name in ("classify_intent", "order_query", "fetch_order", "retrieve_sop", "fixed_steps",
                 "plan_evidence", "gather_evidence", "conclude", "ask_symptoms", "handoff",
                 "kb_answer", "report_request", "chitchat"):
        g.add_node(name, traced_node(name, getattr(n, name)))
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
