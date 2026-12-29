"""模拟业务 MCP Server：订单、物流、日志、链路、代码检索。

- 所有返回都经过脱敏（接口层脱敏）。
- 读工具永远可用；写工具（造数、推状态）只在非 prod 环境注册，生产环境根本看不到。
运行方式：python -m app.mcp_server.server（由 MCP 客户端以 stdio 方式拉起）
"""
from __future__ import annotations

import os
from pathlib import Path

from mcp.server.fastmcp import FastMCP

from app.mcp_server.mock_data import make_logistics, make_orders
from app.tools.desensitize import desensitize
from app.integrations.operations import operations

mcp = FastMCP("order-tools")
_ORDERS = make_orders()
_REPO = Path(__file__).resolve().parents[2] / "mock_repo"


@mcp.tool()
def get_order(order_no: str) -> dict:
    """查询订单基础信息：状态、金额、费用项、关键时间节点。"""
    order = _ORDERS.get(order_no)
    return desensitize(order) if order else {"error": "order_not_found", "order_no": order_no}


@mcp.tool()
def get_logistics(order_no: str) -> dict:
    """查询订单物流与发货时效。"""
    if order_no not in _ORDERS:
        return {"error": "order_not_found", "order_no": order_no}
    return desensitize(make_logistics(order_no))


@mcp.tool()
def search_logs(order_no: str, keyword: str = "", minutes: int = 120, limit: int = 20) -> list[dict]:
    """按订单号、关键字、时间窗口检索服务日志。ERROR 优先，其次时间最新。返回里带 traceId。"""
    return desensitize(operations.search_logs(order_no, keyword, minutes, limit))


@mcp.tool()
def get_mq_delivery(order_no: str) -> dict:
    """按订单号查询履约消息的投递结果。"""
    return operations.mq_delivery(order_no)


@mcp.tool()
def get_mq_consumption(order_no: str, message_id: str) -> dict:
    """按订单号和消息 ID 查询履约消息的消费结果。"""
    return operations.mq_consumption(order_no, message_id)


@mcp.tool()
def get_trace(trace_id: str) -> dict:
    """按 traceId 获取完整调用链（含各节点耗时、状态、异常堆栈）。"""
    return desensitize(operations.trace(trace_id))


@mcp.tool()
def read_code(keyword: str, max_lines: int = 30) -> dict:
    """在主干代码中按关键字检索，返回命中位置和上下文片段（只读）。"""
    snippets = []
    for f in sorted(_REPO.rglob("*.java")):
        lines = f.read_text(encoding="utf-8").splitlines()
        for i, ln in enumerate(lines):
            if keyword.lower() in ln.lower():
                lo, hi = max(0, i - 2), min(len(lines), i + 3)
                snippets.append({"file": f.name, "line": i + 1, "text": "\n".join(lines[lo:hi])})
                break
    return {"keyword": keyword, "snippets": snippets[: max(1, max_lines // 10)]}


if os.getenv("APP_ENV", "test") != "prod":

    @mcp.tool()
    def create_test_order(order_type: str = "normal") -> dict:
        """【仅测试环境】生成指定类型的测试订单。"""
        no = f"2026122499{len(_ORDERS):02d}"
        _ORDERS[no] = {**_ORDERS["202612240001"], "order_no": no, "status": "UNPAID", "shipped_at": None}
        return {"order_no": no, "order_type": order_type, "status": "UNPAID"}

    @mcp.tool()
    def advance_test_order(order_no: str, to_status: str) -> dict:
        """【仅测试环境】推进测试订单状态。"""
        if order_no not in _ORDERS:
            return {"error": "order_not_found"}
        _ORDERS[order_no]["status"] = to_status
        return {"order_no": order_no, "status": to_status}


if __name__ == "__main__":
    mcp.run(transport="stdio")
