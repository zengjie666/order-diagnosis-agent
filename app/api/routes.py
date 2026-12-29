from __future__ import annotations

import asyncio

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from app.rag.ingest import ingest
from app.tools.desensitize import mask_text
from app.intent.rules import extract_order_no
from app.pipeline.stages import GraphStage
from app.diagnosis.store import TaskConflict

router = APIRouter(prefix="/api")


class ChatIn(BaseModel):
    session_id: str = "default"
    text: str
    user_id: str = ""
    notify: bool = False


class JobIn(BaseModel):
    type: str = "generate_report"
    payload: dict = {}


@router.post("/chat")
async def chat(body: ChatIn, request: Request):
    """同步体验：提交到流水线后等待结果（飞书机器人回调可改为异步 + 回消息）。"""
    s = request.app.state.ctx
    sess = s.sessions.get(body.session_id)
    pending = sess.get("pending_task_id")
    if pending and s.diagnosis:
        task = s.diagnosis.store.get(pending)
        if not task or task["status"] != "WAITING_USER":
            sess["pending_task_id"] = None
            pending = None
    requested_order = extract_order_no(body.text)
    if (pending and s.diagnosis and body.text.strip()
            and (not requested_order or requested_order == sess.get("order_no"))):
        try:
            final = await s.diagnosis.run(pending, message=body.text.strip()[:2000])
        except TaskConflict as exc:
            raise HTTPException(409, str(exc))
        result = GraphStage.format_result(final, pending)
        result["answer"] = mask_text(result.get("answer", ""))
        update = result["session_update"]
        history = [*sess.get("history", []), {"user": mask_text(body.text)[:500],
                   "assistant": mask_text(result.get("answer", ""))[:700]}][-3:]
        sess.update(update)
        sess["history"] = history
        s.sessions.put(body.session_id, sess)
        if body.notify and result.get("answer"):
            await s.notifier.send_text(result["answer"][:1500])
        return result
    try:
        job = await s.runner.submit("chat", {"text": body.text, "session": dict(sess), "session_id": body.session_id, "user_id": body.user_id, "notify": body.notify})
    except asyncio.QueueFull:
        raise HTTPException(429, "系统繁忙，请稍后再试")
    try:
        job = await s.runner.wait(job.id, timeout=120)
    except asyncio.TimeoutError:
        raise HTTPException(504, f"处理超时，任务编号 {job.id}")
    if job.status == "failed":
        raise HTTPException(500, job.error)
    update = job.result.get("session_update", {})
    history = sess.get("history", []) if sess.get("order_no") == update.get("order_no") else []
    history = [*history, {"user": mask_text(body.text)[:500],
                          "assistant": mask_text(job.result.get("answer", ""))[:700]}][-3:]
    sess.update(update)
    sess["history"] = history
    s.sessions.put(body.session_id, sess)
    return job.result


@router.post("/jobs")
async def create_job(body: JobIn, request: Request):
    try:
        job = await request.app.state.ctx.runner.submit(body.type, body.payload)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    except asyncio.QueueFull:
        raise HTTPException(429, "队列已满")
    return {"job_id": job.id, "status": job.status}


@router.get("/jobs/{job_id}")
async def get_job(job_id: str, request: Request):
    job = request.app.state.ctx.runner.jobs.get(job_id)
    if not job:
        raise HTTPException(404, "任务不存在")
    return job.to_dict()


@router.get("/dead-letters")
async def dead_letters(request: Request):
    return [j.to_dict() for j in request.app.state.ctx.runner.dead_letters]


@router.post("/kb/reindex")
async def reindex():
    return {"chunks": await asyncio.to_thread(ingest)}


@router.get("/skills")
async def skills(request: Request):
    return [{"name": m.name, "description": m.description, "auto": m.auto}
            for m in request.app.state.ctx.skills.list()]


@router.get("/prompts")
async def prompts(request: Request):
    return request.app.state.ctx.prompts.describe()


@router.get("/tools")
async def tools(request: Request):
    return request.app.state.ctx.hub.describe()
