"""不依赖 LangChain / 网络的核心逻辑测试：python -m unittest discover -s tests -v"""
import asyncio
import os
import unittest
from datetime import datetime
from pathlib import Path

from app.core.evidence import Evidence, IdGen
from app.guard import evidence_guard
from app.intent.rules import extract_order_no, rule_classify
from app.mcp_server.mock_data import make_logs, make_orders, make_traces
from app.pipeline.core import Job, JobRunner, Pipeline
from app.pipeline.stages import NormalizeStage
from app.prompts.registry import PromptRegistry
from app.skills.registry import SkillContext, SkillRegistry
from app.tools.desensitize import desensitize, mask_text
from app.tools.evidence_builders import evidence_from_tool
from app.tools.postprocess import shrink_result
from app.tools.shrink import root_cause_stack, shrink_trace, truncate_text

ROOT = Path(__file__).resolve().parents[1]
NOW = datetime(2026, 12, 24, 12, 0, 0)


class ShrinkTests(unittest.TestCase):
    def test_truncate(self):
        out = truncate_text("a" * 5000, 500)
        self.assertIn("已截断", out)
        self.assertLess(len(out), 600)

    def test_root_cause_stack(self):
        stack = make_traces()["trace-pay-0002"]["spans"][2]["error"]["stack"]
        out = root_cause_stack(stack)
        self.assertTrue(out.startswith("demo.pay.SignatureException"))
        self.assertIn("Caused by", out)

    def test_shrink_trace_keeps_error_path(self):
        out = shrink_trace(make_traces()["trace-pay-0002"])
        self.assertIn("pay-callback-service.handle", out["error_nodes"])
        self.assertEqual([s["depth"] for s in out["spans"]], [0, 1, 2])
        self.assertEqual(out["omitted"], 2)

    def test_shrink_result_limits_logs(self):
        logs = [{"level": "INFO", "message": "m" * 1000, "trace_id": str(i)} for i in range(10)]
        out = shrink_result("search_logs", logs)
        self.assertEqual(len(out), 5)


class DesensitizeTests(unittest.TestCase):
    def test_fields(self):
        out = desensitize({"buyer_phone": "13800001234", "buyer_name": "张三",
                           "receiver_address": "上海市浦东新区某某路 100 号"})
        self.assertEqual(out["buyer_phone"], "138****1234")
        self.assertEqual(out["buyer_name"], "张*")
        self.assertTrue(out["receiver_address"].endswith("***"))

    def test_order_no_not_masked(self):
        out = mask_text("订单 202612240002 电话 13800001234")
        self.assertIn("202612240002", out)
        self.assertIn("138****1234", out)


class GuardTests(unittest.TestCase):
    def setUp(self):
        self.evs = [Evidence("E1", "log", "x"), Evidence("E2", "trace_error", "y", trace_id="t", error_node="a.b")]

    def test_no_citation(self):
        self.assertEqual(evidence_guard.check([], self.evs).reason, "no_citation")

    def test_unknown(self):
        self.assertFalse(evidence_guard.check(["E9"], self.evs).ok)

    def test_weak(self):
        self.assertEqual(evidence_guard.check(["E1"], self.evs).reason, "weak_evidence")

    def test_ok(self):
        self.assertTrue(evidence_guard.check(["E1", "E2"], self.evs).ok)


class IntentRuleTests(unittest.TestCase):
    def test_cases(self):
        self.assertEqual(rule_classify("查询订单 202612240001 的物流")[0], "order_query")
        self.assertEqual(rule_classify("202612240001")[0], "order_query")
        self.assertEqual(rule_classify("订单 202612240002 我已经付款了但是显示未支付")[0], "diagnose")
        self.assertEqual(rule_classify("生成今天的日报")[0], "generate_report")
        self.assertEqual(rule_classify("你好")[0], "chitchat")

    def test_extract(self):
        self.assertEqual(extract_order_no("单号202612240002怎么了"), "202612240002")
        self.assertIsNone(extract_order_no("手机 13800001234"))


class PromptTests(unittest.TestCase):
    def setUp(self):
        self.reg = PromptRegistry(ROOT / "app/prompts/templates")
        os.environ.pop("PROMPT_PLAN_VERSION", None)

    def test_versions_and_active(self):
        self.assertEqual(self.reg.versions("plan"), ["v1", "v2", "v3"])
        self.assertEqual(self.reg.active_version("plan"), "v3")

    def test_env_override(self):
        os.environ["PROMPT_PLAN_VERSION"] = "v1"
        try:
            self.assertEqual(self.reg.active_version("plan"), "v1")
        finally:
            del os.environ["PROMPT_PLAN_VERSION"]

    def test_render_and_strict(self):
        vars_ = dict(tools=[{"name": "get_order", "description": "d"}], skills=[], observations="[]", memory="", guard_reason="", order_brief="o",
                     symptom="s", sop_text="t", evidence_text="e", rounds_left=2)
        msgs, version = self.reg.messages("plan", **vars_)
        self.assertEqual(version, "v3")
        self.assertEqual(msgs[0][0], "system")
        self.assertIn("ERROR", msgs[0][1])
        vars_.pop("symptom")
        with self.assertRaises(Exception):
            self.reg.messages("plan", **vars_)


class SkillTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.reg = SkillRegistry(ROOT / "skills")
        self.orders = make_orders(NOW)

    async def _call_tool(self, name, args):
        return []

    def test_registry(self):
        metas = {m.name: m for m in self.reg.list()}
        self.assertEqual(set(metas), {"fee-consistency-check", "status-timeline-check", "payment-callback-check", "page-display-check"})
        self.assertTrue(metas["fee-consistency-check"].auto)
        self.assertFalse(metas["payment-callback-check"].auto)

    async def test_normal_order_passes(self):
        ctx = SkillContext(self.orders["202612240001"], self._call_tool, NOW)
        for name in ("fee-consistency-check", "status-timeline-check"):
            self.assertTrue((await self.reg.run(name, ctx, IdGen())).passed)

    async def test_ship_timeout(self):
        ctx = SkillContext(self.orders["202612240003"], self._call_tool, NOW)
        res = await self.reg.run("status-timeline-check", ctx, IdGen())
        self.assertFalse(res.passed)
        self.assertIn("未发货", res.findings[0])

    async def test_fee_mismatch_assigns_evidence_id(self):
        ctx = SkillContext(self.orders["202612240004"], self._call_tool, NOW)
        res = await self.reg.run("fee-consistency-check", ctx, IdGen())
        self.assertFalse(res.passed)
        self.assertEqual(res.evidence[0].id, "E1")
        self.assertTrue(res.evidence[0].is_strong)

    async def test_payment_callback_uses_tool(self):
        async def call_tool(name, args):
            self.assertEqual(name, "search_logs")
            return make_logs(NOW)["202612240002"]
        ctx = SkillContext(self.orders["202612240002"], call_tool, NOW)
        res = await self.reg.run("payment-callback-check", ctx, IdGen())
        self.assertIsNotNone(res.evidence[0].trace_id)


class EvidenceBuilderTests(unittest.TestCase):
    def test_trace_evidence(self):
        shrunk = shrink_trace(make_traces()["trace-pay-0002"])
        ev = evidence_from_tool("get_trace", shrunk, IdGen())[0]
        self.assertEqual(ev.trace_id, "trace-pay-0002")
        self.assertEqual(ev.error_node, "pay-callback-service.handle")
        self.assertTrue(ev.is_strong)

    def test_log_evidence_takes_top(self):
        logs = make_logs(NOW)["202612240002"]
        errors_first = sorted(logs, key=lambda r: r["level"] != "ERROR")
        ev = evidence_from_tool("search_logs", errors_first, IdGen())[0]
        self.assertEqual(ev.trace_id, "trace-pay-0002")


class PipelineTests(unittest.IsolatedAsyncioTestCase):
    async def test_normalize(self):
        job = Job("chat", {"text": "  订单 202612240002 异常  "})
        await NormalizeStage().run(job, {})
        self.assertEqual(job.payload["order_no"], "202612240002")

    async def test_retry_then_success(self):
        calls = {"n": 0}

        class Flaky:
            name = "flaky"

            async def run(self, job, ctx):
                calls["n"] += 1
                if calls["n"] == 1:
                    raise RuntimeError("boom")
                job.result = {"ok": True}

        runner = JobRunner({"t": Pipeline("t", [Flaky()], max_retries=1, backoff=0.01)}, workers=2)
        await runner.start()
        try:
            job = await runner.submit("t", {})
            job = await runner.wait(job.id, 5)
        finally:
            await runner.stop()
        self.assertEqual(job.status, "done")
        self.assertEqual(job.stage_log, ["flaky:fail#1:RuntimeError", "flaky:ok"])

    async def test_dead_letter(self):
        class Bad:
            name = "bad"

            async def run(self, job, ctx):
                raise ValueError("nope")

        runner = JobRunner({"t": Pipeline("t", [Bad()], max_retries=0)}, workers=1)
        await runner.start()
        try:
            job = await runner.wait((await runner.submit("t", {})).id, 5)
        finally:
            await runner.stop()
        self.assertEqual(job.status, "failed")
        self.assertEqual(len(runner.dead_letters), 1)

    async def test_backpressure(self):
        runner = JobRunner({"t": Pipeline("t", [])}, workers=1, queue_size=1)   # 未启动工作协程
        await runner.submit("t", {})
        with self.assertRaises(asyncio.QueueFull):
            await runner.submit("t", {})


if __name__ == "__main__":
    unittest.main()
