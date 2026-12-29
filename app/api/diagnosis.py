"""Query and resume persisted diagnosis tasks."""
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from app.diagnosis.store import TaskConflict

router = APIRouter(prefix="/diagnosis", tags=["diagnosis"])


class ResumeIn(BaseModel):
    message: str | None = Field(default=None, min_length=1, max_length=2000)


@router.get("/{task_id}/state")
async def diagnosis_state(task_id: str, request: Request):
    state = await request.app.state.ctx.diagnosis.state(task_id)
    if state is None:
        raise HTTPException(404, "任务不存在")
    return state


@router.post("/{task_id}/resume")
async def resume_diagnosis(task_id: str, body: ResumeIn, request: Request):
    if body.message is not None and not body.message.strip():
        raise HTTPException(422, "补充信息不能为空")
    try:
        result = await request.app.state.ctx.diagnosis.run(
            task_id, message=body.message, recover=body.message is None)
    except KeyError:
        raise HTTPException(404, "任务不存在")
    except TaskConflict as exc:
        raise HTTPException(409, str(exc))
    return {k: result.get(k) for k in ("task_id", "thread_id", "task_status", "answer",
                                       "outcome", "order_no", "evidence", "report", "termination_reason")}
