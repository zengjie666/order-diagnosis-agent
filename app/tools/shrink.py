"""数据收敛：不让模型直接吃原始日志和链路。

对应六项措施里的：调用树裁剪、字段裁剪与堆栈截断、返回大小限制。
"""
from __future__ import annotations

from typing import Any


def truncate_text(s: Any, max_chars: int = 800) -> str:
    s = "" if s is None else str(s)
    if len(s) <= max_chars:
        return s
    head = int(max_chars * 0.7)
    tail = max_chars - head
    return f"{s[:head]}…[已截断{len(s) - max_chars}字]…{s[-tail:]}"


def root_cause_stack(stack: str, max_lines: int = 6) -> str:
    """堆栈只留根因：异常头加最后一个 Caused by 开始的几行。"""
    lines = [ln for ln in (stack or "").splitlines() if ln.strip()]
    if not lines:
        return ""
    idx = 0
    for i, ln in enumerate(lines):
        if ln.strip().startswith("Caused by"):
            idx = i
    picked = lines[idx: idx + max_lines]
    if idx > 0:
        picked = lines[:1] + picked
    return "\n".join(picked)


def shrink_trace(trace: dict, slow_ms: int = 500, max_spans: int = 12) -> dict:
    """把完整链路压成调用树：只保留报错与慢节点及其祖先，其余只留数量。"""
    spans = trace.get("spans", [])
    by_id = {s["span_id"]: s for s in spans}

    def is_error(s: dict) -> bool:
        return s.get("status") == "ERROR"

    def is_hot(s: dict) -> bool:
        return is_error(s) or s.get("duration_ms", 0) >= slow_ms

    keep: set[str] = set()
    hot = [s for s in spans if is_hot(s)]
    if not hot:  # 没有明显异常节点：退而求其次，留最慢的 3 个
        hot = sorted(spans, key=lambda s: s.get("duration_ms", 0), reverse=True)[:3]
    for s in hot:
        cur = s
        while cur is not None and cur["span_id"] not in keep:
            keep.add(cur["span_id"])
            cur = by_id.get(cur.get("parent_id"))

    def depth(s: dict) -> int:
        d, cur = 0, s
        while cur.get("parent_id") in by_id:
            cur = by_id[cur["parent_id"]]
            d += 1
        return d

    kept = [s for s in spans if s["span_id"] in keep]
    kept.sort(key=lambda s: (not is_error(s), spans.index(s)))
    kept = kept[:max_spans]
    kept.sort(key=lambda s: spans.index(s))

    out_spans = []
    for s in kept:
        item = {
            "depth": depth(s),
            "service": s.get("service"),
            "operation": s.get("operation"),
            "duration_ms": s.get("duration_ms"),
            "status": s.get("status"),
        }
        err = s.get("error")
        if err:
            item["error"] = {
                "type": err.get("type"),
                "message": truncate_text(err.get("message"), 200),
                "stack": root_cause_stack(err.get("stack", "")),
            }
        out_spans.append(item)

    return {
        "trace_id": trace.get("trace_id"),
        "total_spans": len(spans),
        "omitted": len(spans) - len(out_spans),
        "error_nodes": [f"{s.get('service')}.{s.get('operation')}" for s in spans if is_error(s)],
        "spans": out_spans,
    }
