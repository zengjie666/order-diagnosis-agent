import tempfile
import unittest
from pathlib import Path
from collections import Counter
from types import SimpleNamespace
from unittest.mock import patch

from app.diagnosis.service import DiagnosisService
from app.diagnosis.store import DiagnosisStore, TaskConflict
from app.graph.checkpointer import open_checkpointer
from app.graph.builder import build_graph
from diagnosis_helpers import FakeNodes, fake_graph
from test_tool_idempotency import CountingHub


class GraphResumeTests(unittest.IsolatedAsyncioTestCase):
    async def test_retry_unavailable_order(self):
        class RetryNodes(FakeNodes):
            async def fetch_order(self, state):
                self.d.counts["order"] += 1
                if self.d.counts["order"] == 1:
                    return {"finished": True, "outcome": "order_unavailable"}
                return {"finished": False, "order": {"order_no": state["order_no"]}}

            async def conclude(self, state):
                return {"guard_ok": True, "outcome": "resolved", "answer": "完成"}

        with tempfile.TemporaryDirectory() as tmp:
            store = DiagnosisStore(str(Path(tmp) / "tasks.sqlite3"))
            settings = SimpleNamespace(diagnosis_lease_s=30, diagnosis_timeout_s=90, max_tool_rounds=3)
            deps = SimpleNamespace(settings=settings, counts=Counter())
            async with open_checkpointer(str(Path(tmp) / "checkpoint.sqlite3")) as saver:
                with patch("app.graph.builder.DiagnosisNodes", RetryNodes):
                    service = DiagnosisService(build_graph(deps, saver), store, None, settings)
                service.prepare("task", {"task_id": "task", "order_no": "123", "user_text": "排查"})
                self.assertEqual((await service.run("task"))["task_status"], "FAILED")
                self.assertEqual((await service.run("task", recover=True))["task_status"], "SUCCESS")
                self.assertEqual(deps.counts["order"], 2)

    async def test_failed_node_reuses_completed_tool_on_recovery(self):
        class FailingNodes(FakeNodes):
            async def fixed_steps(self, state):
                await self.d.hub.call("get_order", {"order_no": state["order_no"]})
                if not self.d.counts["failed"]:
                    self.d.counts["failed"] += 1
                    raise RuntimeError("simulated interruption after tool result")
                return {}

        with tempfile.TemporaryDirectory() as tmp:
            checkpoint = str(Path(tmp) / "checkpoint.sqlite3")
            store = DiagnosisStore(str(Path(tmp) / "tasks.sqlite3"))
            counts, hub = Counter(), CountingHub()
            settings = SimpleNamespace(diagnosis_lease_s=30, diagnosis_timeout_s=90, max_tool_rounds=3)
            deps = SimpleNamespace(settings=settings, counts=counts, hub=hub)
            async with open_checkpointer(checkpoint) as saver:
                with patch("app.graph.builder.DiagnosisNodes", FailingNodes):
                    service = DiagnosisService(build_graph(deps, saver), store, None, settings)
                service.prepare("task", {"task_id": "task", "order_no": "123", "user_text": "发货慢"})
                with self.assertRaises(RuntimeError):
                    await service.run("task")
                self.assertEqual(store.get("task")["status"], "FAILED")
            async with open_checkpointer(checkpoint) as saver:
                with patch("app.graph.builder.DiagnosisNodes", FailingNodes):
                    service = DiagnosisService(build_graph(deps, saver), store, None, settings)
                result = await service.run("task", recover=True)
                self.assertEqual(result["task_status"], "WAITING_USER")
                self.assertEqual(hub.count, 1)
                self.assertEqual(counts["order"], 1)
    async def test_resume_after_reopening_database(self):
        with tempfile.TemporaryDirectory() as tmp:
            checkpoint = str(Path(tmp) / "checkpoint.sqlite3")
            store = DiagnosisStore(str(Path(tmp) / "tasks.sqlite3"))
            counts = Counter()
            settings = SimpleNamespace(diagnosis_lease_s=30, diagnosis_timeout_s=90)
            async with open_checkpointer(checkpoint) as saver:
                service = DiagnosisService(fake_graph(saver, counts), store, None, settings)
                service.prepare("task", {"task_id": "task", "order_no": "123", "user_text": "发货慢"})
                result = await service.run("task")
                self.assertEqual(result["task_status"], "WAITING_USER")
                thread = result["thread_id"]
            async with open_checkpointer(checkpoint) as saver:
                service = DiagnosisService(fake_graph(saver, counts), store, None, settings)
                state = await service.state("task")
                self.assertEqual(state["thread_id"], thread)
                self.assertIn("wait_for_user", state["next"])
                result = await service.run("task", message="昨天支付")
                self.assertEqual(result["task_status"], "SUCCESS")
                self.assertIn("昨天支付", result["symptom"])
                self.assertEqual(counts["order"], 1)
                with self.assertRaises(TaskConflict):
                    await service.run("task", message="重复提交")
