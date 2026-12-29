"""LangGraph 节点。节点只做一件事，返回对 state 的增量更新。"""
from __future__ import annotations

import asyncio
import json
import logging

from app.core.evidence import Evidence, IdGen
from app.graph.deps import Deps
from app.graph.schemas import Conclusion, EvidencePlan
from app.guard import evidence_guard
from app.intent.classifier import classify
from app.skills.registry import SkillContext
from app.store.records import DiagnosisRecord
from app.tools.evidence_builders import evidence_from_tool
from app.tools.shrink import truncate_text

log = logging.getLogger(__name__)


def _tr(state: dict, msg: str) -> list[str]:
    return [*state.get("trace", []), msg]


def _pv(state: dict, **kw) -> dict:
    return {**state.get("prompt_versions", {}), **kw}


def _brief(o: dict) -> str:
    return (f"订单号 {o.get('order_no')}，状态 {o.get('status')}，实付 {o.get('pay_amount')}，"
            f"创建 {o.get('created_at')}，支付 {o.get('paid_at')}，发货 {o.get('shipped_at')}")


def _sop_text(hits: list[dict], max_chars: int = 1200) -> str:
    if not hits:
        return "（未命中相关 SOP）"
    return truncate_text("\n---\n".join(f"[{h['source']}] {h['text']}" for h in hits), max_chars)


def _ev_text(evs: list[dict]) -> str:
    return "\n".join(Evidence(**e).brief() for e in evs) or "（暂无）"


class Nodes:
    def __init__(self, deps: Deps):
        self.d = deps

    # ---------------- 入口 ----------------
    async def classify_intent(self, state: dict) -> dict:
        res = await classify(state["user_text"], self.d.prompts, self.d.get_llm)
        intent = res.intent
        order_no = res.order_no or state.get("order_no")
        # 已经追问过症状，用户这一轮多半是在补充症状，别被当成闲聊
        if state.get("asked_symptoms") and order_no and intent in ("chitchat", "kb_qa"):
            intent = "diagnose"
        pv = _pv(state, **({"intent": res.prompt_version} if res.prompt_version else {}))
        return {
            "intent": intent, "intent_source": res.source, "order_no": order_no,
            "symptom": res.symptom or state["user_text"], "prompt_versions": pv,
            "trace": _tr(state, f"intent={intent}({res.source})"),
        }

    # ---------------- 订单查询（确定性，不走模型） ----------------
    async def order_query(self, state: dict) -> dict:
        no = state["order_no"]
        order, logi = await asyncio.gather(
            self.d.hub.call("get_order", {"order_no": no}),
            self.d.hub.call("get_logistics", {"order_no": no}),
        )
        if isinstance(order, dict) and order.get("error"):
            return {"answer": f"没有找到订单 {no}，请确认订单号。", "finished": True, "outcome": "not_found"}
        fees = "、".join(f"{f['item']} {f['amount']}" for f in order.get("fees", []))
        text = (f"订单 {no}\n状态：{order['status']}\n实付：{order['pay_amount']} {order.get('currency', '')}\n"
                f"费用：{fees}\n创建：{order['created_at']}，支付：{order.get('paid_at')}，发货：{order.get('shipped_at')}\n"
                f"物流：{logi.get('carrier')} {logi.get('tracking_no')}，承诺 {logi.get('promised_ship_hours')} 小时内发货")
        return {"answer": text, "finished": True, "outcome": "query"}

    # ---------------- 诊断流程 ----------------
    async def fetch_order(self, state: dict) -> dict:
        no = state.get("order_no")
        if not no:
            return {"answer": "请提供订单号，我才能帮你排查。", "finished": True, "outcome": "need_order_no"}
        order = await self.d.hub.call("get_order", {"order_no": no})
        if isinstance(order, dict) and order.get("error"):
            return {"answer": f"没有找到订单 {no}，请确认订单号。", "finished": True, "outcome": "not_found"}
        return {"order": order, "evidence": [], "tool_rounds": 0, "finished": False,
                "trace": _tr(state, "order_fetched")}

    async def retrieve_sop(self, state: dict) -> dict:
        try:
            hits = await self.d.search_sop(state.get("symptom") or state["user_text"],
                                           order_status=state["order"]["status"])
        except Exception as exc:                        # 知识库不可用时降级为“无 SOP”，不阻断诊断
            log.warning("sop retrieval failed: %s", exc)
            hits = []
        return {"sop_hits": [h.to_dict() for h in hits],
                "trace": _tr(state, f"sop_hits={len(hits)}")}

    async def run_auto_skills(self, state: dict) -> dict:
        evs = list(state.get("evidence", []))
        ids = IdGen(len(evs))
        ctx = SkillContext(order=state["order"], call_tool=self.d.hub.call)
        found = []
        for meta in self.d.skills.list():
            if not meta.auto:
                continue
            res = await self.d.skills.run(meta.name, ctx, ids)
            if not res.passed:
                evs.extend(e.to_dict() for e in res.evidence)
                found.append(meta.name)
        return {"evidence": evs, "trace": _tr(state, f"auto_skill_findings={found}")}

    async def plan_evidence(self, state: dict) -> dict:
        rounds = state.get("tool_rounds", 0)
        left = self.d.settings.max_tool_rounds - rounds
        if left <= 0:
            return {"plan_done": True}
        try:
            messages, version = self.d.prompts.messages(
                "plan",
                tools=self.d.hub.describe(),
                skills=[{"name": m.name, "description": m.description}
                        for m in self.d.skills.list() if not m.auto],
                order_brief=_brief(state["order"]),
                symptom=state.get("symptom") or "",
                sop_text=_sop_text(state.get("sop_hits", [])),
                evidence_text=_ev_text(state.get("evidence", [])),
                rounds_left=left,
            )
            plan: EvidencePlan = await self.d.llm().with_structured_output(EvidencePlan).ainvoke(messages)
        except Exception as exc:                        # 规划失败就直接去下结论，由证据守卫兜底
            log.warning("plan failed: %s", exc)
            return {"plan_done": True, "trace": _tr(state, "plan_failed")}
        return {"plan": plan.model_dump(), "plan_done": plan.done or not plan.steps,
                "prompt_versions": _pv(state, plan=version),
                "trace": _tr(state, f"plan_steps={[s.name for s in plan.steps]}")}

    async def _run_step(self, step: dict, state: dict, ids: IdGen) -> list[Evidence]:
        name = step.get("name", "")
        try:
            args = json.loads(step.get("args_json") or "{}")
        except json.JSONDecodeError:
            args = {}
        if step.get("kind") == "skill":
            ctx = SkillContext(order=state["order"], call_tool=self.d.hub.call)
            return (await self.d.skills.run(name, ctx, ids)).evidence
        if name in ("get_order", "get_logistics", "search_logs"):
            args.setdefault("order_no", state["order_no"])
        result = await self.d.hub.call(name, args)       # 白名单、超时、收敛都在 hub 里
        return evidence_from_tool(name, result, ids)

    async def gather_evidence(self, state: dict) -> dict:
        steps = state.get("plan", {}).get("steps", [])[:3]
        evs = list(state.get("evidence", []))
        ids = IdGen(len(evs))
        outs = await asyncio.gather(*(self._run_step(s, state, ids) for s in steps), return_exceptions=True)
        for step, out in zip(steps, outs):
            if isinstance(out, Exception):
                evs.append(Evidence(ids(), "log", f"调用 {step.get('name')} 失败：{type(out).__name__}").to_dict())
            else:
                evs.extend(e.to_dict() for e in out)
        return {"evidence": evs, "tool_rounds": state.get("tool_rounds", 0) + 1,
                "trace": _tr(state, f"evidence_total={len(evs)}")}

    async def conclude(self, state: dict) -> dict:
        evs = [Evidence(**e) for e in state.get("evidence", [])]
        if not evs:
            return {"guard_ok": False, "guard_reason": "no_evidence"}
        try:
            messages, version = self.d.prompts.messages(
                "conclude", order_brief=_brief(state["order"]),
                sop_text=_sop_text(state.get("sop_hits", [])), evidence_text=_ev_text(state["evidence"]),
            )
            c: Conclusion = await self.d.llm().with_structured_output(Conclusion).ainvoke(messages)
        except Exception as exc:
            log.warning("conclude failed: %s", exc)
            return {"guard_ok": False, "guard_reason": "llm_error"}
        g = evidence_guard.check(c.cited_evidence_ids, evs)
        update = {"conclusion": c.model_dump(), "guard_ok": g.ok, "guard_reason": g.reason,
                  "prompt_versions": _pv(state, conclude=version),
                  "trace": _tr(state, f"guard={g.reason}")}
        if g.ok:
            cites = "\n".join(f"- {e.brief()}" for e in g.cited)
            update.update(
                answer=(f"结论：{c.root_cause}\n定位：{c.location or '见依据'}\n依据：\n{cites}\n处理建议：{c.solution}"),
                outcome="resolved",
            )
            self.d.records.add(DiagnosisRecord(
                state["order_no"], "resolved", c.root_cause, c.cited_evidence_ids, update["prompt_versions"]))
        return update

    async def ask_symptoms(self, state: dict) -> dict:
        self.d.records.add(DiagnosisRecord(state.get("order_no") or "", "asked_symptoms"))
        return {"answer": "我目前没有足够的证据定位原因。请补充具体症状：在哪个页面、做了什么操作、大概什么时间、看到了什么提示。",
                "outcome": "asked_symptoms"}

    async def handoff(self, state: dict) -> dict:
        who = self.d.settings.handoff_contact_name
        self.d.records.add(DiagnosisRecord(state.get("order_no") or "", "handoff"))
        return {"answer": f"目前还无法定位原因，请扫码联系 {who}，并提供订单号和已收集的诊断信息。",
                "outcome": "handoff",
                "contact": {"name": who, "qr_url": self.d.settings.handoff_qr_url}}

    # ---------------- 其他意图 ----------------
    async def kb_answer(self, state: dict) -> dict:
        try:
            hits = await self.d.search_sop(state["user_text"])
        except Exception as exc:
            log.warning("kb retrieval failed: %s", exc)
            hits = []
        if not hits:
            return {"answer": "知识库里没有找到相关内容，建议补充订单号后让我直接排查。", "outcome": "kb_miss"}
        context = "\n---\n".join(f"[{h.source}] {h.text}" for h in hits)
        messages, version = self.d.prompts.messages("kb_answer", context=context, question=state["user_text"])
        resp = await self.d.llm().ainvoke(messages)
        return {"answer": resp.content, "outcome": "kb_answer",
                "prompt_versions": _pv(state, kb_answer=version)}

    async def report_request(self, state: dict) -> dict:
        return {"answer": "已创建诊断日报生成任务，完成后会推送给你。", "outcome": "report_requested",
                "followup_job": {"type": "generate_report", "payload": {"period": "daily", "notify": True}}}

    async def chitchat(self, state: dict) -> dict:
        return {"answer": "我是订单智能诊断助手：发订单号可以查订单信息，描述问题我会帮你排查，也可以问我流程和 SOP。",
                "outcome": "chitchat"}
