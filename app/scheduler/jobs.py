"""定时任务：内容生成（日报）与知识库重建。"""
from __future__ import annotations

import asyncio
import logging

from apscheduler.schedulers.asyncio import AsyncIOScheduler

from app.core.config import settings

log = logging.getLogger(__name__)


def setup_scheduler(runner, reindex, memory=None) -> AsyncIOScheduler:
    sch = AsyncIOScheduler(timezone="Asia/Shanghai")

    async def daily_report():
        job = await runner.submit("generate_report", {"period": "daily", "notify": True})
        log.info("scheduled daily report submitted: %s", job.id)

    async def kb_reindex():
        n = await asyncio.to_thread(reindex)
        log.info("scheduled kb reindex done: %s chunks", n)

    sch.add_job(daily_report, "cron", hour=settings.report_cron_hour, id="daily_report")
    sch.add_job(kb_reindex, "interval", hours=settings.reindex_interval_hours, id="kb_reindex")
    if memory:
        sch.add_job(memory.cleanup, "interval", hours=1, id="memory_cleanup")
    return sch
