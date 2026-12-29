"""Coordinate checkpoint execution and task lifecycle without changing chat callers."""
from __future__ import annotations

import asyncio
import json
import time
import traceback
from pathlib import Path

from langgraph.types import Command

from app.diagnosis.store import DiagnosisStore, TaskConflict, TaskStatus
from app.diagnosis.tool_context import tool_context
from app.graph.execution import execution_deadline


class DiagnosisService:
    def __init__(self, graph, store: DiagnosisStore, memory, settings):
        self.graph, self.store, self.memory, self.settings = graph, store, memory, settings

    def prepare(self, task_id: str, initial: dict):
        self.store.create(task_id, initial.get("user_id", ""), initial.get("session_id", ""),
                          initial.get("order_no"), initial)
        self.store.queue(task_id)

    @staticmethod
    def config(thread_id: str):
        return {"configurable": {"thread_id": thread_id}, "recursion_limit": 50}

    async def state(self, task_id: str) -> dict | None:
        task = self.store.get(task_id)
        if not task:
            return None
        snapshot = await self.graph.aget_state(self.config(task["thread_id"]))
        return {"task_id": task_id, "thread_id": task["thread_id"], "status": task["status"],
                "stage": (snapshot.next[0] if task["status"] == TaskStatus.RUNNING and snapshot.next else task["stage"]),
                "error": task["error"],
                "created_at": task["created_at"], "started_at": task["started_at"],
                "finished_at": task["finished_at"], "next": list(snapshot.next),
                "state": snapshot.values, "tool_calls": self.store.calls(task_id)}

    async def run(self, task_id: str, message: str | None = None, recover: bool = False) -> dict:
        task = self.store.get(task_id)
        if not task:
            raise KeyError(task_id)
        allowed = ({TaskStatus.WAITING_USER} if message is not None else
                   {TaskStatus.FAILED, TaskStatus.TIMEOUT, TaskStatus.RUNNING, TaskStatus.QUEUED, TaskStatus.CREATED}
                   if recover else {TaskStatus.QUEUED, TaskStatus.CREATED})
        owner = self.store.claim(task_id, allowed, self.settings.diagnosis_lease_s)
        parent = asyncio.current_task()

        async def heartbeat():
            while True:
                await asyncio.sleep(max(1, self.settings.diagnosis_lease_s / 3))
                if not self.store.renew(task_id, owner, self.settings.diagnosis_lease_s):
                    parent.cancel()
                    return

        pulse = asyncio.create_task(heartbeat())
        token = tool_context.set((self.store, task_id, owner))
        deadline_token = execution_deadline.set(time.time() + self.settings.diagnosis_timeout_s)
        config = self.config(task["thread_id"])
        try:
            snapshot = await self.graph.aget_state(config)
            if message is not None:
                if not snapshot.values or not snapshot.next or "wait_for_user" not in snapshot.next:
                    raise TaskConflict("任务没有等待用户补充的检查点")
                graph_input = Command(resume=message)
            elif snapshot.values:
                if any(t.interrupts for t in snapshot.tasks):
                    raise TaskConflict("任务正在等待用户补充信息")
                if (recover and not snapshot.next and snapshot.values.get("outcome") == "order_unavailable"
                        and snapshot.values.get("intent") == "diagnose"):
                    await self.graph.aupdate_state(config, {"finished": False, "outcome": ""},
                                                   as_node="classify_intent")
                    snapshot = await self.graph.aget_state(config)
                graph_input = None
            else:
                graph_input = json.loads(task["input_json"])
                graph_input["deadline"] = time.time() + self.settings.diagnosis_timeout_s
            if graph_input is None and not snapshot.next:
                result = dict(snapshot.values)
            else:
                async with asyncio.timeout(self.settings.diagnosis_timeout_s):
                    result = await self.graph.ainvoke(graph_input, config=config, durability="sync")
            if result.get("__interrupt__"):
                status, stage = TaskStatus.WAITING_USER, "wait_for_user"
            elif result.get("outcome") == "handoff":
                status, stage = TaskStatus.WAITING_MANUAL, "handoff"
            elif result.get("outcome") == "order_unavailable":
                status, stage = TaskStatus.FAILED, "order_unavailable"
            else:
                status, stage = TaskStatus.SUCCESS, "complete"
            if self.memory and result.get("intent") == "diagnose":
                self.memory.save_task(task_id, task.get("session_id") or "",
                    {k: result.get(k) for k in ("order_no", "symptom", "outcome", "evidence",
                     "observations", "fixed_progress", "termination_reason", "report", "trace")})
            self.store.finish(task_id, owner, status, stage)
            result["task_id"] = task_id
            result["thread_id"] = task["thread_id"]
            result["task_status"] = str(status)
            result.pop("__interrupt__", None)
            return result
        except BaseException as exc:
            status = TaskStatus.TIMEOUT if isinstance(exc, TimeoutError) else TaskStatus.FAILED
            frames = traceback.extract_tb(exc.__traceback__)[-4:]
            summary = type(exc).__name__ + " " + " > ".join(
                f"{Path(f.filename).name}:{f.lineno}:{f.name}" for f in frames)
            try:
                self.store.finish(task_id, owner, status, "interrupted", summary)
            except TaskConflict:
                pass
            raise
        finally:
            execution_deadline.reset(deadline_token)
            tool_context.reset(token)
            pulse.cancel()
            await asyncio.gather(pulse, return_exceptions=True)
