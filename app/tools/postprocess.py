"""工具结果回给模型之前的统一收敛：按工具类型裁剪，再限制总长度。"""
from __future__ import annotations

import json
from typing import Any

from app.tools.shrink import shrink_trace, truncate_text


def shrink_result(tool: str, data: Any, max_chars: int = 2000) -> Any:
    if tool == "get_trace" and isinstance(data, dict) and "spans" in data:
        data = shrink_trace(data)
    elif tool == "search_logs" and isinstance(data, list):
        data = [
            {**item, "message": truncate_text(item.get("message"), 240)}
            for item in data[:5]            # 只给最相关的 5 条（error 优先、最新优先）
        ]
    elif tool == "read_code" and isinstance(data, dict):
        data = {
            **data,
            "snippets": [
                {**s, "text": truncate_text(s.get("text"), 600)}
                for s in data.get("snippets", [])[:3]
            ],
        }
    raw = json.dumps(data, ensure_ascii=False)
    if len(raw) > max_chars and not isinstance(data, (dict, list)):
        return truncate_text(raw, max_chars)
    if len(raw) > max_chars:
        # 结构化数据超长：退化成截断后的文本，并明确告诉模型被截断了
        return {"_truncated": True, "preview": truncate_text(raw, max_chars)}
    return data
