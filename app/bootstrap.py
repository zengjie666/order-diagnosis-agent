"""装配所有组件：工具中心、知识库、skills、提示词、LangGraph、流水线、调度器。"""
from __future__ import annotations

from types import SimpleNamespace

from app.core.config import settings
from app.graph.builder import build_graph
from app.diagnosis.store import DiagnosisStore
from app.diagnosis.service import DiagnosisService
from app.graph.deps import Deps
from app.llm.factory import get_llm, llm_available
from app.mcp_client.hub import ToolHub
from app.memory.store import MemoryStore, SessionStore
from app.memory.cases import CaseMemory
from app.notify.feishu import FeishuNotifier
from app.pipeline.core import JobRunner, Pipeline
from app.pipeline.stages import (CollectRecordsStage, GenerateReportStage, GraphStage, NormalizeStage,
                                 NotifyStage, PostprocessStage)
from app.prompts.registry import PromptRegistry
from app.rag.ingest import ingest
from app.rag.retriever import search_sop
from app.scheduler.jobs import setup_scheduler
from app.skills.registry import SkillRegistry
from app.store.records import RecordStore


async def build_state(checkpointer=None) -> SimpleNamespace:
    hub = ToolHub()
    await hub.start()
    prompts = PromptRegistry(settings.prompts_dir)
    skills = SkillRegistry(settings.skills_dir)
    records = RecordStore()
    notifier = FeishuNotifier(settings.feishu_webhook)
    memory = MemoryStore()
    cases = CaseMemory(memory)
    deps = Deps(hub=hub, skills=skills, prompts=prompts,
                get_llm=get_llm if llm_available() else None,
                search_sop=search_sop, records=records, notifier=notifier, settings=settings, memory=memory, cases=cases)
    graph = build_graph(deps, checkpointer)
    diagnosis = DiagnosisService(graph, DiagnosisStore(settings.diagnosis_db), memory, settings) if checkpointer else None

    holder: dict = {}

    async def submit(job_type: str, payload: dict):
        return await holder["runner"].submit(job_type, payload)

    graph_stage = GraphStage(graph, memory, cases, diagnosis)

    def prepare(job):
        if job.type == "chat" and (job.payload.get("text") or "").strip():
            graph_stage.prepare(job)

    pipelines = {
        "chat": Pipeline("chat", [NormalizeStage(), graph_stage, PostprocessStage(submit),
                                  NotifyStage(notifier)], stage_timeout=settings.stage_timeout_s + 10),
        "generate_report": Pipeline("report", [CollectRecordsStage(records),
                                               GenerateReportStage(prompts, get_llm),
                                               NotifyStage(notifier, "report")],
                                    stage_timeout=settings.stage_timeout_s),
    }
    runner = JobRunner(pipelines, workers=settings.worker_count, on_submit=prepare)
    holder["runner"] = runner
    sessions = SessionStore()
    scheduler = setup_scheduler(runner, ingest, memory)
    scheduler.add_job(sessions.cleanup, "interval", minutes=1, id="session_cleanup")
    return SimpleNamespace(hub=hub, prompts=prompts, skills=skills, records=records, graph=graph,
                           runner=runner, scheduler=scheduler, sessions=sessions,
                           memory=memory, cases=cases, diagnosis=diagnosis, notifier=notifier)
