"""工具中心：统一接入 MCP，并做白名单、超时、收敛。

- prod 环境只放行只读工具；非 prod 才放行写工具。
- 每次调用有超时；结果先收敛再交给模型。
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import sys
from typing import Any

from app.core.config import settings
from app.tools.postprocess import shrink_result
from app.diagnosis.tool_context import tool_context
from app.diagnosis.progress import emit, tool_label

log = logging.getLogger(__name__)
READ_ONLY = {"get_order", "get_logistics", "search_logs", "get_trace", "read_code", "get_mq_delivery", "get_mq_consumption"}


class ToolNotAllowed(Exception):
    pass


def normalize(raw: Any) -> Any:
    def decode(value):
        if isinstance(value, str):
            try:
                return json.loads(value)
            except json.JSONDecodeError:
                return value
        return value

    if isinstance(raw, list) and raw and all(isinstance(b, dict) and "text" in b for b in raw):
        decoded = [decode(b["text"]) for b in raw]
        return decoded[0] if len(decoded) == 1 else decoded
    data = decode(raw)
    if isinstance(data, dict) and set(data) == {"result"}:
        return data["result"]
    return data


class ToolHub:
    def __init__(self, server_args: list[str] | None = None):
        self._args = server_args or ["-m", "app.mcp_server.server"]
        self._client = None
        self._tools: dict[str, Any] = {}

    async def start(self) -> None:
        from langchain_mcp_adapters.client import MultiServerMCPClient

        self._client = MultiServerMCPClient({
            "order": {
                "command": sys.executable, "args": self._args, "transport": "stdio",
                "env": {**os.environ, "APP_ENV": settings.app_env, "PYTHONPATH": os.getcwd()},
            }
        })
        tools = await self._client.get_tools()
        for t in tools:
            if settings.app_env == "prod" and t.name not in READ_ONLY:
                continue                       # 生产环境根本不注册写工具
            self._tools[t.name] = t
        log.info("tools ready: %s", sorted(self._tools))

    async def stop(self) -> None:
        self._client = None

    def describe(self) -> list[dict]:
        return [{"name": n, "description": (t.description or "").strip().split("\n")[0],
                 "parameters": t.args}
                for n, t in self._tools.items()]

    async def call(self, name: str, args: dict, shrink: bool = True) -> Any:
        context = tool_context.get()
        if context is None:
            return await self._call(name, args, shrink)
        store, task_id, owner = context
        label = tool_label(name)
        # The same task can revisit a step after a checkpoint replay.
        call_id, cached, result = store.begin_call(
            task_id, name, args, name in READ_ONLY, settings.tool_result_ttl_s, owner)
        if cached:
            emit(task_id, {"type": "tool", "label": label, "status": "cached"})
            return result
        emit(task_id, {"type": "tool", "label": label, "status": "running"})
        try:
            result = await self._call(name, args, shrink)
        except BaseException as exc:
            status = "UNKNOWN" if isinstance(exc, (TimeoutError, asyncio.CancelledError)) or name not in READ_ONLY else "FAILED"
            store.end_call(call_id, status, error=type(exc).__name__, owner=owner)
            emit(task_id, {"type": "tool", "label": label, "status": "failed"})
            raise
        failed = isinstance(result, dict) and (result.get("error") or result.get("status") == "unavailable")
        if failed:
            store.end_call(call_id, "FAILED" if name in READ_ONLY else "UNKNOWN",
                           error="tool_result_error", owner=owner)
        else:
            store.end_call(call_id, "SUCCESS", result=result, owner=owner)
        emit(task_id, {"type": "tool", "label": label, "status": "failed" if failed else "done"})
        return result

    async def _call(self, name: str, args: dict, shrink: bool = True) -> Any:
        tool = self._tools.get(name)
        if tool is None:
            raise ToolNotAllowed(name)
        raw = await asyncio.wait_for(tool.ainvoke(args), timeout=settings.tool_timeout_s)
        data = normalize(raw)
        if isinstance(data, dict) and set(data) == {"result"}:
            data = data["result"]
        if name == "search_logs" and isinstance(data, dict) and "message" in data:
            data = [data]
        return shrink_result(name, data, settings.tool_result_max_chars) if shrink else data
