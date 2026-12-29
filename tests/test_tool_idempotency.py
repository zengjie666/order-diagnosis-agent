import asyncio
import tempfile
import unittest
from pathlib import Path

from app.diagnosis.store import DiagnosisStore, TaskConflict
from app.diagnosis.tool_context import tool_context
from app.mcp_client.hub import ToolHub


class CountingHub(ToolHub):
    def __init__(self):
        super().__init__()
        self.count = 0
        self.failure = None

    async def _call(self, name, args, shrink=True):
        self.count += 1
        if self.failure:
            raise self.failure
        return {"count": self.count}


class ToolJournalTests(unittest.IsolatedAsyncioTestCase):
    async def test_read_reuse_and_timeout_retry(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = DiagnosisStore(str(Path(tmp) / "db.sqlite3"))
            store.create("task", "", "", "123", {})
            hub = CountingHub()
            token = tool_context.set((store, "task", None))
            try:
                first = await hub.call("get_order", {"order_no": "123"})
                self.assertEqual(first, await hub.call("get_order", {"order_no": "123"}))
                self.assertEqual(hub.count, 1)
                hub.failure = TimeoutError()
                with self.assertRaises(TimeoutError):
                    await hub.call("search_logs", {"order_no": "123"})
                hub.failure = None
                await hub.call("search_logs", {"order_no": "123"})
                self.assertEqual(hub.count, 3)
                calls = store.calls("task")
                self.assertEqual(len(calls), 2)
                self.assertEqual(calls[1]["attempts"], 2)
            finally:
                tool_context.reset(token)

    async def test_unknown_write_is_not_retried(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = DiagnosisStore(str(Path(tmp) / "db.sqlite3"))
            store.create("task", "", "", "123", {})
            hub = CountingHub()
            hub.failure = TimeoutError()
            token = tool_context.set((store, "task", None))
            try:
                with self.assertRaises(TimeoutError):
                    await hub.call("future_write", {"order_no": "123"})
                hub.failure = None
                with self.assertRaises(TaskConflict):
                    await hub.call("future_write", {"order_no": "123"})
                self.assertEqual(hub.count, 1)
                self.assertEqual(store.calls("task")[0]["status"], "UNKNOWN")
            finally:
                tool_context.reset(token)
