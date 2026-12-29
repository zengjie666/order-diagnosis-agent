"""流水线阶段：聊天诊断流水线与日报内容生成流水线。"""
from __future__ import annotations

import asyncio
import time

from typing import Awaitable, Callable

from app.intent.rules import extract_order_no
from app.pipeline.core import Job
from app.tools.desensitize import mask_text


class NormalizeStage:
    name = "normalize"
    retries = 0

    async def run(self, job: Job, ctx: dict) -> None:
        text = (job.payload.get("text") or "").strip()[:2000]
        if not text:
            raise ValueError("empty text")
        job.payload["text"] = text
        job.payload["order_no"] = job.payload.get("order_no") or extract_order_no(text)


class GraphStage:
    """调用 LangGraph 诊断图。"""
    name = "graph"
    retries = 0

    def __init__(self, graph, memory=None, cases=None, diagnosis=None):
        self.graph, self.memory, self.cases = graph, memory, cases
        self.diagnosis = diagnosis

    def initial(self, job: Job) -> dict:
        sess = job.payload.get("session") or {}
        from app.core.config import settings
        text = (job.payload.get("text") or "").strip()[:2000]
        order_no = job.payload.get("order_no") or extract_order_no(text) or sess.get("order_no")
        same_order = order_no == sess.get("order_no")
        user_id = job.payload.get("user_id") or ""
        prefs = self.memory.facts(user_id) if self.memory and user_id else {}
        return {
            "request_id": job.id, "task_id": job.id, "user_text": text,
            "session_id": job.payload.get("session_id", ""), "user_id": user_id,
            "order_no": order_no, "asked_symptoms": bool(sess.get("asked_symptoms")) if same_order else False,
            "symptom": sess.get("symptom") if same_order else None,
            "session_summary": ("\n".join(
                f"用户 {h['user']} 助手 {h['assistant']}" for h in sess.get("history", []))
                if same_order else ""),
            "evidence": list(sess.get("evidence", [])) if same_order else [],
            "preferences": prefs, "tool_rounds": 0, "prompt_versions": {}, "trace": [],
            "deadline": time.time() + settings.diagnosis_timeout_s,
        }
    def prepare(self, job: Job):
        if self.diagnosis:
            self.diagnosis.prepare(job.id, self.initial(job))

    async def run(self, job: Job, ctx: dict) -> None:
        if self.diagnosis:
            final = await self.diagnosis.run(job.id)
        else:
            final = await self.graph.ainvoke(self.initial(job), config={"recursion_limit": 50})
            if self.memory and final.get("intent") == "diagnose":
                self.memory.save_task(job.id, job.payload.get("session_id", ""),
                    {k: final.get(k) for k in ("order_no", "symptom", "outcome", "evidence",
                     "observations", "fixed_progress", "termination_reason", "report", "trace")})
        job.result = self.format_result(final, job.id)

    @staticmethod
    def format_result(final: dict, task_id: str) -> dict:
        outcome = final.get("outcome")
        report = final.get("report") or {}
        if final.get("intent") == "diagnose" and not report:
            report = {"order_no": final.get("order_no"), "symptom": final.get("symptom"),
                      "status": outcome or "incomplete", "evidence": final.get("evidence", []),
                      "termination_reason": final.get("termination_reason") or final.get("guard_reason")}
        return {
            "answer": final.get("answer", ""), "outcome": outcome, "intent": final.get("intent"),
            "order_no": final.get("order_no"), "evidence": final.get("evidence", []),
            "report": report, "contact": final.get("contact"), "task_id": task_id, "termination_reason": final.get("termination_reason"),
            "thread_id": final.get("thread_id"), "task_status": final.get("task_status"),
            "prompt_versions": final.get("prompt_versions", {}), "trace": final.get("trace", []),
            "followup_job": final.get("followup_job"),
            "session_update": {
                "order_no": final.get("order_no"), "asked_symptoms": outcome == "asked_symptoms",
                "symptom": final.get("symptom") if outcome == "asked_symptoms" else None,
                "summary": (final.get("symptom") or "")[-1000:] if outcome == "asked_symptoms" else "",
                "evidence": final.get("evidence", []) if outcome == "asked_symptoms" else [],
                "pending_task_id": task_id if final.get("task_status") == "WAITING_USER" else None,
            },
        }



class PostprocessStage:
    """出口再脱敏一次；需要的话提交后续任务（如日报生成）。"""
    name = "postprocess"
    retries = 0

    def __init__(self, submit: Callable[[str, dict], Awaitable]):
        self.submit = submit

    async def run(self, job: Job, ctx: dict) -> None:
        job.result["answer"] = mask_text(job.result.get("answer", ""))
        follow = job.result.get("followup_job")
        if follow:
            sub = await self.submit(follow["type"], follow.get("payload", {}))
            job.result["followup_job_id"] = sub.id


class NotifyStage:
    name = "notify"

    def __init__(self, notifier, field: str = "answer"):
        self.notifier, self.field = notifier, field

    async def run(self, job: Job, ctx: dict) -> None:
        if job.payload.get("notify") and job.result:
            await self.notifier.send_text(str(job.result.get(self.field, ""))[:1500])


class CollectRecordsStage:
    name = "collect_records"
    retries = 0

    def __init__(self, records):
        self.records = records

    async def run(self, job: Job, ctx: dict) -> None:
        hours = 24 if job.payload.get("period", "daily") == "daily" else 24 * 7
        ctx["records"] = self.records.recent(hours)


class GenerateReportStage:
    """内容生成：根据诊断记录生成日报。没有记录时不调用模型。"""
    name = "generate_report"

    def __init__(self, prompts, get_llm):
        self.prompts, self.get_llm = prompts, get_llm

    async def run(self, job: Job, ctx: dict) -> None:
        recs = ctx.get("records", [])
        if not recs:
            job.result = {"report": "统计周期内暂无诊断记录。", "total": 0}
            return
        text = "\n".join(f"- 订单 {r.order_no}｜{r.outcome}｜{r.root_cause or '-'}" for r in recs[:200])
        messages, version = self.prompts.messages(
            "report_daily", period=job.payload.get("period", "daily"),
            total=len(recs), records_text=text)
        resp = await self.get_llm().ainvoke(messages)
        job.result = {"report": resp.content, "total": len(recs), "prompt_version": version}
