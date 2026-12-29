import tempfile
import unittest
from pathlib import Path

from app.core.config import settings
from app.diagnosis.service import DiagnosisService
from app.diagnosis.store import DiagnosisStore
from app.graph.builder import build_graph
from app.graph.checkpointer import open_checkpointer
from app.graph.deps import Deps
from app.mcp_client.hub import ToolHub
from app.prompts.registry import PromptRegistry
from app.rag.retriever import SopHit
from app.skills.registry import SkillRegistry
from app.store.records import RecordStore


class OrderHub(ToolHub):
    async def _call(self, name, args, shrink=True):
        if name != "get_order":
            raise AssertionError(name)
        return {"order_no": args["order_no"], "status": "PAID", "pay_amount": 105,
                "fees": [{"item": "商品", "amount": 100}]}


async def fee_sop(query, order_status=None):
    return [SopHit("费用不一致", 1, "sop/fee_mismatch.md", "订单费用金额不一致", "现象")]


class DiagnosisIntegrationTests(unittest.IsolatedAsyncioTestCase):
    async def test_real_workflow_with_mock_order(self):
        deps = Deps(hub=OrderHub(), skills=SkillRegistry(settings.skills_dir),
                    prompts=PromptRegistry(settings.prompts_dir), get_llm=None,
                    search_sop=fee_sop, records=RecordStore(), notifier=None, settings=settings)
        with tempfile.TemporaryDirectory() as tmp:
            store = DiagnosisStore(str(Path(tmp) / "tasks.sqlite3"))
            async with open_checkpointer(str(Path(tmp) / "checkpoints.sqlite3")) as saver:
                service = DiagnosisService(build_graph(deps, saver), store, None, settings)
                service.prepare("fee", {"task_id": "fee", "request_id": "fee",
                    "order_no": "202612240012", "user_text": "订单 202612240012 费用不一致，请排查"})
                result = await service.run("fee")
                self.assertEqual(result["task_status"], "SUCCESS")
                self.assertEqual(result["outcome"], "resolved")
                self.assertIn("5", result["report"]["root_cause"])
                self.assertEqual(store.calls("fee")[0]["tool_name"], "get_order")
