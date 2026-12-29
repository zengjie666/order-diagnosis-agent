"""异步处理流水线：队列 + 工作协程池 + 分阶段执行 + 重试 + 死信。

一个任务（Job）按顺序经过若干阶段（Stage）。每个阶段有超时和重试；
最终失败的任务进入死信列表，便于排查和人工补偿。队列有界，满了直接拒绝（背压）。
"""
from __future__ import annotations

import asyncio
import logging
import time
import uuid
from dataclasses import asdict, dataclass, field
from typing import Protocol

log = logging.getLogger(__name__)


@dataclass
class Job:
    type: str
    payload: dict
    id: str = field(default_factory=lambda: uuid.uuid4().hex)
    status: str = "queued"            # queued | running | done | failed
    result: dict | None = None
    error: str | None = None
    stage_log: list[str] = field(default_factory=list)
    created_at: float = field(default_factory=time.time)
    finished_at: float | None = None

    def to_dict(self) -> dict:
        d = asdict(self)
        d["payload"] = {k: v for k, v in self.payload.items() if k != "session"}
        return d


class Stage(Protocol):
    name: str

    async def run(self, job: Job, ctx: dict) -> None: ...


class PipelineError(Exception):
    pass


class Pipeline:
    def __init__(self, name: str, stages: list[Stage], stage_timeout: float = 90,
                 max_retries: int = 1, backoff: float = 0.5):
        self.name, self.stages = name, stages
        self.stage_timeout, self.max_retries, self.backoff = stage_timeout, max_retries, backoff

    async def execute(self, job: Job) -> None:
        ctx: dict = {}
        for stage in self.stages:
            retries = getattr(stage, "retries", self.max_retries)
            for attempt in range(retries + 1):
                try:
                    await asyncio.wait_for(stage.run(job, ctx), self.stage_timeout)
                    job.stage_log.append(f"{stage.name}:ok")
                    break
                except Exception as exc:
                    job.stage_log.append(f"{stage.name}:fail#{attempt + 1}:{type(exc).__name__}")
                    if attempt >= retries:
                        raise PipelineError(f"{stage.name}: {exc}") from exc
                    await asyncio.sleep(self.backoff * (2 ** attempt))


class JobRunner:
    def __init__(self, pipelines: dict[str, Pipeline], workers: int = 4,
                 queue_size: int = 1000, keep_jobs: int = 2000, on_submit=None):
        self.pipelines = pipelines
        self.workers = workers
        self.keep_jobs = keep_jobs
        self.queue: asyncio.Queue[Job] = asyncio.Queue(maxsize=queue_size)
        self.jobs: dict[str, Job] = {}
        self.dead_letters: list[Job] = []
        self._events: dict[str, asyncio.Event] = {}
        self._tasks: list[asyncio.Task] = []
        self.on_submit = on_submit

    async def start(self) -> None:
        self._tasks = [asyncio.create_task(self._worker(i)) for i in range(self.workers)]

    async def stop(self) -> None:
        for t in self._tasks:
            t.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)

    async def submit(self, job_type: str, payload: dict) -> Job:
        if job_type not in self.pipelines:
            raise ValueError(f"unknown job type: {job_type}")
        job = Job(job_type, payload)
        if self.queue.full():
            raise asyncio.QueueFull
        if self.on_submit:
            self.on_submit(job)
        self.queue.put_nowait(job)            # 队列满会抛 asyncio.QueueFull，上层转成 429
        self.jobs[job.id] = job
        self._events[job.id] = asyncio.Event()
        if len(self.jobs) > self.keep_jobs:   # 只保留最近的任务
            for old in list(self.jobs)[: len(self.jobs) - self.keep_jobs]:
                self.jobs.pop(old, None)
                self._events.pop(old, None)
        return job

    async def wait(self, job_id: str, timeout: float = 90) -> Job:
        await asyncio.wait_for(self._events[job_id].wait(), timeout)
        return self.jobs[job_id]

    async def _worker(self, idx: int) -> None:
        while True:
            job = await self.queue.get()
            job.status = "running"
            try:
                await self.pipelines[job.type].execute(job)
                job.status = "done"
            except Exception as exc:
                job.status, job.error = "failed", str(exc)
                self.dead_letters.append(job)
                log.error("job %s failed: %s", job.id, exc)
            finally:
                job.finished_at = time.time()
                if job.id in self._events:
                    self._events[job.id].set()
                self.queue.task_done()
