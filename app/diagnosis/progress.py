"""Public execution events for the chat UI. No prompts or model reasoning are emitted."""
from __future__ import annotations

import asyncio
from collections import defaultdict

_subscribers: dict[str, set[asyncio.Queue]] = defaultdict(set)


def subscribe(task_id: str, queue: asyncio.Queue):
    _subscribers[task_id].add(queue)


def unsubscribe(task_id: str, queue: asyncio.Queue):
    subscribers = _subscribers.get(task_id)
    if subscribers:
        subscribers.discard(queue)
        if not subscribers:
            _subscribers.pop(task_id, None)


def enqueue(queue: asyncio.Queue, event: dict):
    if queue.full():
        queue.get_nowait()
    queue.put_nowait(event)


def emit(task_id: str | None, event: dict):
    for queue in tuple(_subscribers.get(task_id, ())):
        enqueue(queue, event)


TOOL_LABELS = {
    "get_order": "查询订单", "get_logistics": "查询物流",
    "search_logs": "查询业务日志", "get_trace": "查询调用链",
    "get_mq_delivery": "查询消息投递", "get_mq_consumption": "查询消息消费",
    "read_code": "查看相关代码",
}


def tool_label(name: str) -> str:
    return TOOL_LABELS.get(name, "调用诊断工具")
