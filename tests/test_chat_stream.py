import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

import httpx
from fastapi import FastAPI

from app.api.routes import router
from app.core.config import settings
from app.diagnosis.service import DiagnosisService
from app.diagnosis.store import DiagnosisStore
from app.graph.builder import build_graph
from app.graph.checkpointer import open_checkpointer
from app.graph.deps import Deps
from app.memory.store import SessionStore
from app.pipeline.core import JobRunner, Pipeline
from app.pipeline.stages import GraphStage, NormalizeStage
from app.prompts.registry import PromptRegistry
from app.skills.registry import SkillRegistry
from app.store.records import RecordStore
from test_diagnosis_integration import OrderHub, fee_sop


class ChatStreamTests(unittest.IsolatedAsyncioTestCase):
    async def test_stream_contains_observed_steps_and_final_result(self):
        with tempfile.TemporaryDirectory() as tmp:
            deps = Deps(hub=OrderHub(), skills=SkillRegistry(settings.skills_dir),
                        prompts=PromptRegistry(settings.prompts_dir), get_llm=None,
                        search_sop=fee_sop, records=RecordStore(), notifier=None, settings=settings)
            async with open_checkpointer(str(Path(tmp) / "checkpoints.sqlite3")) as saver:
                graph = build_graph(deps, saver)
                store = DiagnosisStore(str(Path(tmp) / "tasks.sqlite3"))
                service = DiagnosisService(graph, store, None, settings)
                stage = GraphStage(graph, diagnosis=service)
                runner = JobRunner({"chat": Pipeline("chat", [NormalizeStage(), stage])},
                                   on_submit=stage.prepare)
                await runner.start()
                try:
                    app = FastAPI()
                    app.include_router(router)
                    app.state.ctx = SimpleNamespace(runner=runner, diagnosis=service, sessions=SessionStore())
                    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                                 base_url="http://test") as client:
                        response = await client.post("/api/chat/stream", json={
                            "session_id": "stream-test", "text": "订单 202612240012 费用不一致，请排查"})
                    events = [json.loads(frame[6:]) for frame in response.text.split("\n\n")
                              if frame.startswith("data: ")]
                    self.assertEqual(response.status_code, 200)
                    self.assertTrue(any(e["type"] == "step" and e["status"] == "running" for e in events))
                    self.assertTrue(any(e["type"] == "tool" for e in events))
                    self.assertEqual(events[-1]["type"], "result")
                    self.assertEqual(events[-1]["result"]["outcome"], "resolved")
                    self.assertFalse(any("args" in e for e in events[:-1]))
                finally:
                    await runner.stop()
