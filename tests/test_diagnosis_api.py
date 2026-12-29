import tempfile
import unittest
from collections import Counter
from pathlib import Path
from types import SimpleNamespace

import httpx
from fastapi import FastAPI

from app.api.diagnosis import router
from app.diagnosis.service import DiagnosisService
from app.diagnosis.store import DiagnosisStore
from app.graph.checkpointer import open_checkpointer
from diagnosis_helpers import fake_graph


class DiagnosisApiTests(unittest.IsolatedAsyncioTestCase):
    async def test_state_and_resume(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = DiagnosisStore(str(Path(tmp) / "tasks.sqlite3"))
            settings = SimpleNamespace(diagnosis_lease_s=30, diagnosis_timeout_s=90)
            async with open_checkpointer(str(Path(tmp) / "checkpoint.sqlite3")) as saver:
                service = DiagnosisService(fake_graph(saver, Counter()), store, None, settings)
                service.prepare("task", {"task_id": "task", "order_no": "123", "user_text": "发货慢"})
                await service.run("task")
                app = FastAPI()
                app.include_router(router)
                app.state.ctx = SimpleNamespace(diagnosis=service)
                async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                             base_url="http://test") as client:
                    state = await client.get("/diagnosis/task/state")
                    self.assertEqual(state.json()["status"], "WAITING_USER")
                    response = await client.post("/diagnosis/task/resume", json={"message": "昨天支付"})
                    self.assertEqual(response.json()["task_status"], "SUCCESS")
                    self.assertEqual((await client.post("/diagnosis/task/resume", json={"message": "重复"})).status_code, 409)
                    self.assertEqual((await client.get("/diagnosis/missing/state")).status_code, 404)
