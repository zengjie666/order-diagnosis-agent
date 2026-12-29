"""Order Diagnosis Agent's SOP and observation driven diagnostic workflow."""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import time
from datetime import datetime
from decimal import Decimal, InvalidOperation
from typing import Literal

from pydantic import BaseModel

from app.core.evidence import Evidence, IdGen
from app.graph.nodes import Nodes, _brief, _ev_text, _pv, _sop_text, _tr
from app.graph.schemas import Conclusion, EvidencePlan
from app.graph.execution import deadline_for
from app.graph.sop import SopConfig, load_sop
from app.guard import evidence_guard
from app.memory.context import bounded_context
from app.tools.desensitize import mask_text
from app.skills.registry import SkillContext
from app.store.records import DiagnosisRecord
from app.tools.evidence_builders import evidence_from_tool
from app.tools.shrink import truncate_text

log = logging.getLogger(__name__)


class Review(BaseModel):
    verdict: Literal["supported", "conflict", "insufficient"]
    reason: str


class DiagnosisNodes(Nodes):
    def remaining(self, state: dict) -> float:
        return max(0, deadline_for(state) - time.time())

    async def limited(self, state: dict, factory, limit: float | None = None):
        seconds = self.remaining(state)
        if limit is not None:
            seconds = min(seconds, limit)
        if seconds <= 0:
            raise TimeoutError("diagnosis deadline reached")
        return await asyncio.wait_for(factory(), seconds)

    async def classify_intent(self, state: dict) -> dict:
        try:
            update = await self.limited(state, lambda: super(DiagnosisNodes, self).classify_intent(state))
        except TimeoutError:
            update = {"intent": "diagnose", "order_no": state.get("order_no"),
                      "symptom": state["user_text"], "intent_source": "deadline"}
        if state.get("asked_symptoms") and update.get("order_no"):
            update["intent"] = "diagnose"
            if state.get("symptom"):
                update["symptom"] = state["symptom"] + "；" + state["user_text"]
        return update

    async def fetch_order(self, state: dict) -> dict:
        try:
            result = await self.limited(state, lambda: super(DiagnosisNodes, self).fetch_order(state),
                                        self.d.settings.tool_timeout_s)
            if not result.get("finished"):
                result["evidence"] = [e for e in state.get("evidence", []) if e.get("order_no") == state.get("order_no")]
            return result
        except Exception as exc:
            return {"finished": True, "outcome": "order_unavailable",
                    "answer": "暂时无法查询订单，请稍后重试。", "termination_reason": type(exc).__name__}

    async def retrieve_sop(self, state: dict) -> dict:
        try:
            hits = await self.limited(state, lambda: self.d.search_sop(
                state.get("symptom") or state["user_text"], order_status=state["order"]["status"]))
            config = load_sop(hits[0].source) if hits else None
        except Exception as exc:
            log.warning("SOP unavailable: %s", exc)
            hits, config = [], None
        memories = []
        if config and self.d.cases:
            try:
                memories = await self.limited(state, lambda: asyncio.to_thread(
                    self.d.cases.retrieve, config.scenario, state["order"]["status"], state.get("symptom") or "", config.version))
            except Exception as exc:
                log.warning("case retrieval skipped: %s", exc)
        return {"sop_hits": [h.to_dict() for h in hits], "sop_config": config.model_dump() if config else {},
                "memories": memories, "fixed_progress": [], "observations": [],
                "trace": _tr(state, f"sop={config.id if config else 'unmatched'}")}

    async def execute_step(self, step: dict, state: dict, ids: IdGen):
        name = step["name"]
        args = dict(step.get("args", {}))
        allowed = state.get("sop_config", {}).get("allowed_tools", [])
        started = time.monotonic()
        attempts = 0
        evidence = []
        result = None
        status, summary = "failed", ""
        if step.get("kind") == "tool" and name not in allowed:
            return [], {"name": name, "status": "not_available", "args": args, "evidence_ids": [], "elapsed_ms": 0}
        if name in {"get_order", "get_logistics", "search_logs", "get_mq_delivery", "get_mq_consumption"}:
            if args.get("order_no", state["order_no"]) != state["order_no"]:
                raise ValueError("order mismatch")
            args["order_no"] = state["order_no"]
        if name == "get_trace":
            known = {e.get("trace_id") for e in state.get("evidence", []) if e.get("order_no") == state["order_no"]}
            if args.get("trace_id") not in known or not args.get("trace_id"):
                raise ValueError("trace not found in current order observations")
        if name == "get_mq_consumption":
            known = {o.get("message_id") for o in state.get("observations", [])}
            if args.get("message_id") not in known or not args.get("message_id"):
                raise ValueError("message not found in current order observations")
        for attempt in range(self.d.settings.tool_retries + 1):
            attempts += 1
            try:
                if step.get("kind") == "skill":
                    ctx = SkillContext(order=state["order"], call_tool=self.d.hub.call)
                    result = await self.limited(state, lambda: self.d.skills.run(name, ctx, ids),
                                                self.d.settings.tool_timeout_s)
                    evidence = result.evidence
                    summary = "；".join(result.findings)
                else:
                    result = await self.limited(state, lambda: self.d.hub.call(name, args),
                                                self.d.settings.tool_timeout_s)
                    if isinstance(result, dict) and (result.get("error") or result.get("status") in {"empty", "unavailable"}):
                        status, summary = "empty", str(result)
                        break
                    evidence = evidence_from_tool(name, result, ids)
                    if name in {"get_order", "get_logistics"} and isinstance(result, dict) and result:
                        evidence = [Evidence(ids(), "order_snapshot", json.dumps(result, ensure_ascii=False))]
                    if name in {"get_mq_delivery", "get_mq_consumption"} and isinstance(result, dict):
                        if result.get("status") == "ok":
                            evidence = [Evidence(ids(), "mq_result", json.dumps(result, ensure_ascii=False))]
                    summary = json.dumps(result, ensure_ascii=False, default=str)
                status = "ok" if summary not in ("[]", "{}", "") else "empty"
                break
            except (TimeoutError, OSError) as exc:
                status, summary = "timeout" if isinstance(exc, TimeoutError) else "failed", type(exc).__name__
                if self.remaining(state) <= 0:
                    break
            except Exception as exc:
                status, summary = "failed", type(exc).__name__
                break
        for ev in evidence:
            ev.order_no = state["order_no"]
            ev.source = name
            ev.observed_at = datetime.now().isoformat(timespec="seconds")
        observation = {"name": name, "args": args, "status": status, "summary": truncate_text(summary, 1000),
                       "attempts": attempts, "elapsed_ms": int((time.monotonic() - started) * 1000),
                       "evidence_ids": [e.id for e in evidence]}
        if name in {"get_mq_delivery", "get_mq_consumption"} and isinstance(result, dict):
            observation["message_id"] = result.get("message_id")
        return evidence, observation

    async def fixed_steps(self, state: dict) -> dict:
        config = SopConfig.model_validate(state["sop_config"]) if state.get("sop_config") else None
        evs = list(state.get("evidence", []))
        observations, progress = list(state.get("observations", [])), []
        ids = IdGen(len(evs))
        for step in config.required_steps if config else []:
            if any(str(state["order"].get(k)) != v for k, v in step.when.items()):
                progress.append({"name": step.name, "status": "skipped"})
                continue
            if self.remaining(state) <= 0:
                break
            try:
                found, obs = await self.execute_step(step.model_dump(), state, ids)
            except Exception as exc:
                found, obs = [], {"name": step.name, "status": "failed", "summary": type(exc).__name__}
            evs.extend(e.to_dict() for e in found)
            observations.append(obs)
            progress.append({"name": step.name, "status": obs["status"]})
        return {"evidence": evs, "observations": observations, "fixed_progress": progress}

    async def plan_evidence(self, state: dict) -> dict:
        left = self.d.settings.max_tool_rounds - state.get("tool_rounds", 0)
        if not state.get("sop_config"):
            return {"plan_done": True, "termination_reason": "sop_unmatched"}
        if left <= 0 or self.remaining(state) <= 0:
            return {"plan_done": True, "termination_reason": "round_limit" if left <= 0 else "deadline"}
        allowed = set(state["sop_config"].get("allowed_tools", []))
        tools = [t for t in self.d.hub.describe() if t["name"] in allowed]
        context = bounded_context(state.get("memories", []), state.get("preferences", {}), state.get("session_summary", ""))
        try:
            messages, version = self.d.prompts.messages(
                "plan", order_brief=_brief(state["order"]), symptom=state.get("symptom") or "",
                sop_text=_sop_text(state.get("sop_hits", [])),
                tools=json.dumps(tools, ensure_ascii=False),
                observations=json.dumps(state.get("observations", []), ensure_ascii=False),
                evidence_text=_ev_text(state.get("evidence", [])), memory=context,
                guard_reason=state.get("guard_reason", ""), rounds_left=left)
            plan = await self.limited(state, lambda: self.d.llm().with_structured_output(EvidencePlan).ainvoke(messages))
            valid_ids = {m["id"] for m in state.get("memories", [])}
            used_ids = set(state.get("used_case_ids", [])) | (set(plan.case_ids) & valid_ids)
            return {"plan": plan.model_dump(), "used_case_ids": sorted(used_ids),
                    "prompt_versions": _pv(state, plan=version), "plan_done": plan.done or not plan.steps,
                    "termination_reason": "agent_finished" if plan.done or not plan.steps else ""}
        except Exception as exc:
            log.warning("planning unavailable: %s", exc)
            return {"plan_done": True, "termination_reason": "planning_unavailable"}

    async def gather_evidence(self, state: dict) -> dict:
        evs = list(state.get("evidence", []))
        observations = list(state.get("observations", []))
        ids = IdGen(len(evs))
        for step in state.get("plan", {}).get("steps", [])[:3]:
            if self.remaining(state) <= 0:
                break
            try:
                args = json.loads(step.get("args_json") or "{}")
                if not isinstance(args, dict) or step.get("kind") != "tool":
                    raise ValueError("invalid step")
                if step["name"] in {"get_order", "get_logistics", "search_logs", "get_mq_delivery", "get_mq_consumption"}:
                    args.setdefault("order_no", state["order_no"])
                signature = (step["name"], {**args})
                if any(o.get("name") == signature[0] and o.get("args") == signature[1]
                       for o in observations):
                    observations.append({"name": step["name"], "args": args, "status": "duplicate"})
                    continue
                found, obs = await self.execute_step({"kind": "tool", "name": step["name"], "args": args}, state, ids)
                evs.extend(e.to_dict() for e in found)
                observations.append(obs)
            except Exception as exc:
                observations.append({"name": step.get("name"), "status": "failed", "summary": type(exc).__name__})
        return {"evidence": evs, "observations": observations, "tool_rounds": state.get("tool_rounds", 0) + 1}

    def rule_conclusion(self, state: dict, evs: list[Evidence]) -> Conclusion | None:
        """Conclusions supported by exact business comparisons."""
        order = state.get("order") or {}
        if state.get("sop_config", {}).get("id") == "fee_mismatch":
            finding = next((e for e in evs if e.source == "fee-consistency-check"
                            and e.kind == "skill_finding"), None)
            try:
                total = sum((Decimal(str(f["amount"])) for f in order.get("fees", [])), Decimal("0"))
                paid = Decimal(str(order["pay_amount"]))
            except (KeyError, InvalidOperation, TypeError):
                return None
            if finding and abs(paid - total) >= Decimal("0.01"):
                return Conclusion(root_cause=f"费用明细合计与实付金额相差 {paid - total} 元",
                                  location="订单费用核对", solution="核对优惠、退款与费用项，确认差额来源后处理。",
                                  cited_evidence_ids=[finding.id], confidence=1)
        if state.get("sop_config", {}).get("id") == "page_render_issue":
            finding = next((e for e in evs if e.source == "page-display-check"
                            and e.kind == "skill_finding"), None)
            if finding and order.get("displayed_status") and order["displayed_status"] != order.get("status"):
                return Conclusion(root_cause="页面展示状态与订单业务状态不一致",
                                  location="页面状态展示", solution="核对页面字段映射与接口返回，修正展示后复查。",
                                  cited_evidence_ids=[finding.id], confidence=1)
        return None

    async def conclude(self, state: dict) -> dict:
        result = await self._conclude(state)
        result["conclusion_attempts"] = state.get("conclusion_attempts", 0) + 1
        return result

    async def _conclude(self, state: dict) -> dict:
        evs = [Evidence(**e) for e in state.get("evidence", [])]
        if not state.get("sop_config"):
            return {"guard_ok": False, "guard_reason": "sop_unmatched"}
        if not evs:
            return {"guard_ok": False, "guard_reason": "no_evidence"}
        review_version = None
        try:
            rule = self.rule_conclusion(state, evs)
            if rule:
                c, version = rule, "business-rule"
            else:
                messages, version = self.d.prompts.messages(
                    "conclude", order_brief=_brief(state["order"]), sop_text=_sop_text(state.get("sop_hits", [])),
                    evidence_text=_ev_text(state["evidence"]))
                language = state.get("preferences", {}).get("language", {}).get("value", "zh-CN")
                messages = [*messages, ("human", "输出语言 " + language)]
                c = await self.limited(state, lambda: self.d.llm().with_structured_output(Conclusion).ainvoke(messages))
            g = evidence_guard.check(c.cited_evidence_ids, evs)
            if not g.ok or any(e.order_no != state["order_no"] for e in g.cited):
                return {"guard_ok": False, "guard_reason": "invalid_evidence"}
            if not rule:
                cited_text = "\n".join(e.brief() for e in g.cited)
                review_messages, review_version = self.d.prompts.messages(
                    "review", root_cause=c.root_cause, evidence_text=cited_text)
                review = await self.limited(state, lambda: self.d.llm().with_structured_output(Review).ainvoke(review_messages))
                if review.verdict != "supported":
                    return {"guard_ok": False, "guard_reason": review.verdict}
        except Exception as exc:
            log.warning("conclusion unavailable: %s", exc)
            return {"guard_ok": False, "guard_reason": "conclusion_unavailable"}
        cites = "\n".join(f"- {e.brief()}" for e in g.cited)
        report = {"order_no": state["order_no"], "symptom": state.get("symptom"), "status": "resolved",
                  "root_cause": c.root_cause, "location": c.location, "solution": c.solution,
                  "evidence": [e.to_dict() for e in g.cited], "case_ids": state.get("used_case_ids", [])}
        self.d.records.add(DiagnosisRecord(
            state["order_no"], "resolved", c.root_cause, c.cited_evidence_ids, _pv(state, conclude=version, **({"review": review_version} if review_version else {}))))
        if self.d.memory:
            scenario = state.get("sop_config", {}).get("scenario", "")
            data = {"scenario": scenario, "order_status": state["order"]["status"],
                    "symptom": mask_text(state.get("symptom", "")), "root_cause": c.root_cause,
                    "solution": c.solution, "effective_steps": [o["name"] for o in state.get("observations", [])
                                                               if o.get("evidence_ids")],
                    "evidence_summary": [e.summary for e in g.cited],
                    "sop_version": state.get("sop_config", {}).get("version")}
            fingerprint = hashlib.sha256(json.dumps(data, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
            try:
                self.d.memory.candidate(fingerprint, data)
                self.d.memory.record_use(state["request_id"], report["case_ids"])
            except Exception:
                log.exception("case candidate could not be saved")
        prefs = state.get("preferences", {})
        brief = prefs.get("output_format", {}).get("value") == "brief"
        english = prefs.get("language", {}).get("value") == "en-US"
        if english and version == "business-rule":
            if state.get("sop_config", {}).get("id") == "fee_mismatch":
                c.root_cause = "The fee total differs from the paid amount."
                c.location = "Fee reconciliation"
                c.solution = "Reconcile discounts, refunds and fee items to identify the difference."
            else:
                c.root_cause = "The displayed status differs from the order status."
                c.location = "Page status display"
                c.solution = "Check the page field mapping against the order response."
            report.update(root_cause=c.root_cause, location=c.location, solution=c.solution)
        if english:
            answer = f"Conclusion: {c.root_cause}\nLocation: {c.location}\nEvidence:\n{cites}\nRecommendation: {c.solution}"
        else:
            answer = f"结论：{c.root_cause}\n定位：{c.location or '见依据'}\n依据：\n{cites}\n处理建议：{c.solution}"
        if brief:
            answer = f"{c.root_cause}\n{c.solution}"
        return {"guard_ok": True, "guard_reason": "ok", "conclusion": c.model_dump(), "report": report,
                "prompt_versions": _pv(state, conclude=version, **({"review": review_version} if review_version else {})), "outcome": "resolved", "answer": answer}
