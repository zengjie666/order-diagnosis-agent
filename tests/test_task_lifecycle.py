import tempfile
import time
import unittest
from pathlib import Path

from app.diagnosis.store import DiagnosisStore, TaskConflict, TaskStatus


class LifecycleTests(unittest.TestCase):
    def test_claim_and_recover_expired_task(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = DiagnosisStore(str(Path(tmp) / "db.sqlite3"))
            store.create("task", "user", "session", "123", {"user_text": "test"})
            store.queue("task")
            owner = store.claim("task", {TaskStatus.QUEUED}, 30)
            with self.assertRaises(TaskConflict):
                store.claim("task", {TaskStatus.RUNNING}, 30)
            call_id, _, _ = store.begin_call("task", "get_order", {"order_no": "123"}, True, 300)
            with store.db() as db:
                db.execute("UPDATE diagnosis_tasks SET lease_until=? WHERE task_id=?", (time.time() - 1, "task"))
            next_owner = store.claim("task", {TaskStatus.RUNNING}, 30)
            self.assertNotEqual(owner, next_owner)
            self.assertEqual(store.calls("task")[0]["status"], "UNKNOWN")
            with self.assertRaises(TaskConflict):
                store.finish("task", owner, TaskStatus.SUCCESS, "complete")
            store.finish("task", next_owner, TaskStatus.FAILED, "failed", "example")
            self.assertEqual(store.get("task")["status"], TaskStatus.FAILED)
