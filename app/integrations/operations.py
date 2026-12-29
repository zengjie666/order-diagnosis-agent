"""Operational data adapters used by the local MCP server."""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Protocol

from app.mcp_server.mock_data import make_logs, make_traces


class OperationsAdapter(Protocol):
    def search_logs(self, order_no: str, keyword: str, minutes: int, limit: int) -> list[dict]: ...
    def trace(self, trace_id: str) -> dict: ...
    def mq_delivery(self, order_no: str) -> dict: ...
    def mq_consumption(self, order_no: str, message_id: str) -> dict: ...


class RealOperationsAdapter:
    """Integration points for future business services."""
    def search_logs(self, order_no: str, keyword: str, minutes: int, limit: int) -> list[dict]:
        raise NotImplementedError("Log service is not configured")

    def trace(self, trace_id: str) -> dict:
        raise NotImplementedError("APM service is not configured")

    def mq_delivery(self, order_no: str) -> dict:
        raise NotImplementedError("MQ delivery service is not configured")

    def mq_consumption(self, order_no: str, message_id: str) -> dict:
        raise NotImplementedError("MQ consumption service is not configured")


class MockOperationsAdapter:
    def __init__(self):
        self.logs = make_logs()
        self.traces = make_traces()

    def search_logs(self, order_no: str, keyword: str, minutes: int, limit: int) -> list[dict]:
        since = datetime.now() - timedelta(minutes=minutes)
        kw = keyword.lower()
        rows = [r for r in self.logs.get(order_no, []) if datetime.fromisoformat(r["ts"]) >= since
                and (not kw or kw in r["message"].lower() or kw in r["service"].lower())]
        rows.sort(key=lambda r: r["ts"], reverse=True)
        rows.sort(key=lambda r: r["level"] != "ERROR")
        return rows[:limit]

    def trace(self, trace_id: str) -> dict:
        return self.traces.get(trace_id) or {"error": "trace_not_found", "trace_id": trace_id}

    def mq_delivery(self, order_no: str) -> dict:
        if order_no == "202612240006":
            raise TimeoutError("simulated timeout")
        if order_no not in {"202612240003", "202612240008", "202612240010", "202612240011"}:
            return {"status": "empty", "order_no": order_no}
        return {"status": "ok", "order_no": order_no, "message_id": "msg-" + order_no,
                "delivery": "failed" if order_no in {"202612240008", "202612240010"} else "delivered",
                "ts": datetime.now().isoformat(timespec="seconds")}

    def mq_consumption(self, order_no: str, message_id: str) -> dict:
        if message_id != "msg-" + order_no or order_no not in {"202612240003", "202612240011"}:
            return {"status": "empty", "order_no": order_no}
        return {"status": "ok", "order_no": order_no, "message_id": message_id,
                "consumption": "failed", "service": "fulfillment-consumer",
                "ts": (datetime.now() - timedelta(minutes=2)).isoformat(timespec="seconds")}


operations: OperationsAdapter = MockOperationsAdapter()
