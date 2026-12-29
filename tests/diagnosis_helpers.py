"""Deterministic nodes for persistence tests, without a model or external MCP."""
from types import SimpleNamespace
from unittest.mock import patch

from app.graph.builder import build_graph


class FakeNodes:
    def __init__(self, deps):
        self.d = deps

    async def classify_intent(self, state):
        return {"intent": "diagnose"}

    async def fetch_order(self, state):
        self.d.counts["order"] += 1
        return {"order": {"order_no": state["order_no"]}, "finished": False}

    async def retrieve_sop(self, state):
        return {"sop_config": {"id": "test"}}

    async def fixed_steps(self, state):
        return {}

    async def plan_evidence(self, state):
        return {"plan_done": True}

    async def conclude(self, state):
        return {"guard_ok": bool(state.get("resume_message")), "outcome": "resolved",
                "answer": "诊断完成", "conclusion_attempts": state.get("conclusion_attempts", 0) + 1}

    async def ask_symptoms(self, state):
        return {"outcome": "asked_symptoms", "answer": "请补充时间"}

    def __getattr__(self, name):
        async def unused(state):
            return {}
        return unused


def fake_graph(saver, counts):
    deps = SimpleNamespace(settings=SimpleNamespace(diagnosis_timeout_s=90, max_tool_rounds=3),
                           counts=counts)
    with patch("app.graph.builder.DiagnosisNodes", FakeNodes):
        return build_graph(deps, saver)
