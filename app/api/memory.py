"""Local memory management endpoints for the demonstration application."""
import asyncio
from typing import Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

router = APIRouter(prefix="/api/memory", tags=["memory"])


class FactIn(BaseModel):
    value: str = Field(max_length=200)
    source: str
    expected_version: int = 0


class CaseDecision(BaseModel):
    status: Literal["active", "disabled"]
    confirmation: str


@router.get("/facts/{user_id}")
async def facts(user_id: str, request: Request):
    return request.app.state.ctx.memory.facts(user_id)


@router.put("/facts/{user_id}/{key}")
async def set_fact(user_id: str, key: str, body: FactIn, request: Request):
    try:
        version = request.app.state.ctx.memory.set_fact(user_id, key, body.value, body.source, body.expected_version)
        return {"version": version}
    except ValueError as exc:
        raise HTTPException(409, str(exc))


@router.delete("/facts/{user_id}/{key}")
async def delete_fact(user_id: str, key: str, request: Request):
    request.app.state.ctx.memory.delete_fact(user_id, key)
    return {"deleted": True}


@router.get("/cases")
async def cases(request: Request, status: str | None = None):
    return request.app.state.ctx.memory.cases(status)


@router.post("/cases/{case_id}/decision")
async def decide_case(case_id: str, body: CaseDecision, request: Request):
    ctx = request.app.state.ctx
    try:
        ctx.memory.case_status(case_id, body.status, body.confirmation)
    except KeyError:
        raise HTTPException(404, "案例不存在")
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    try:
        await asyncio.to_thread(ctx.cases.sync, case_id)
        return {"id": case_id, "status": body.status, "index_synced": True}
    except Exception:
        return {"id": case_id, "status": body.status, "index_synced": False}


@router.post("/cases/reindex")
async def reindex_cases(request: Request):
    await asyncio.to_thread(request.app.state.ctx.cases.sync)
    return {"indexed": True}


@router.get("/tasks/{task_id}")
async def task(task_id: str, request: Request):
    result = request.app.state.ctx.memory.task(task_id)
    if result is None:
        raise HTTPException(404, "任务不存在或已过期")
    return result


@router.delete("/cases/{case_id}")
async def delete_case(case_id: str, request: Request):
    ctx = request.app.state.ctx
    try:
        ctx.memory.case_status(case_id, "disabled", "用户删除")
    except KeyError:
        raise HTTPException(404, "案例不存在")
    try:
        await asyncio.to_thread(ctx.cases.sync, case_id)
    except Exception:
        return {"deleted": False, "status": "disabled", "index_synced": False}
    ctx.memory.delete_case(case_id)
    return {"deleted": True}


@router.post("/cases/seed")
async def seed_cases(request: Request):
    ctx = request.app.state.ctx
    case_id = ctx.memory.candidate("demo-shipping-mq", {
        "scenario": "超时未发货", "order_status": "PAID", "sop_version": "v1",
        "symptom": "支付后长时间未发货，履约服务未发现明确异常",
        "root_cause": "履约消息消费失败",
        "effective_steps": ["search_logs", "get_mq_delivery", "get_mq_consumption", "search_logs"],
        "solution": "由履约负责人核对消费结果并补偿处理",
        "evidence_summary": ["模拟消息消费结果为失败"],
    })
    ctx.memory.case_status(case_id, "active", "演示预置的模拟业务结果")
    try:
        await asyncio.to_thread(ctx.cases.sync, case_id)
        return {"id": case_id, "index_synced": True}
    except Exception:
        return {"id": case_id, "index_synced": False}
