"""飞书通知：配置了 webhook 才真正发送，否则只打日志。"""
from __future__ import annotations

import logging

log = logging.getLogger(__name__)


class FeishuNotifier:
    def __init__(self, webhook: str = ""):
        self.webhook = webhook

    async def send_text(self, text: str) -> None:
        if not self.webhook:
            log.info("[feishu:dry-run] %s", text[:200])
            return
        import httpx

        async with httpx.AsyncClient(timeout=10) as client:
            await client.post(self.webhook, json={"msg_type": "text", "content": {"text": text}})
