"""把工具结果转成证据：证据是结论的依据，必须带 traceId / 报错节点 / 代码位置。"""
from __future__ import annotations

from typing import Any, Callable

from app.core.evidence import Evidence
from app.tools.shrink import truncate_text


def evidence_from_tool(name: str, result: Any, make_id: Callable[[], str]) -> list[Evidence]:
    out: list[Evidence] = []
    if name == "search_logs" and isinstance(result, list) and result:
        top = result[0]                                   # 已按 ERROR 优先、时间最新排序
        out.append(Evidence(
            make_id(), "log",
            truncate_text(f"[{top.get('level')}] {top.get('service')}：{top.get('message')}", 300),
            trace_id=top.get("trace_id"),
        ))
    elif name == "get_trace" and isinstance(result, dict) and result.get("error_nodes"):
        errs = [s for s in result.get("spans", []) if s.get("error")]
        root = errs[-1]["error"] if errs else {}
        node = result["error_nodes"][0]
        out.append(Evidence(
            make_id(), "trace_error",
            truncate_text(
                f"调用链 {result.get('trace_id')} 报错节点 {'、'.join(result['error_nodes'])}；"
                f"根因 {root.get('type')}：{root.get('message')}", 400),
            trace_id=result.get("trace_id"), error_node=node,
        ))
    elif name == "read_code" and isinstance(result, dict) and result.get("snippets"):
        s = result["snippets"][0]
        out.append(Evidence(
            make_id(), "code", truncate_text(s.get("text"), 300),
            code_location=f"{s.get('file')}:{s.get('line')}",
        ))
    return out
