"""证据模型：结论必须引用证据，证据决定结论能不能下。"""
from __future__ import annotations

from dataclasses import asdict, dataclass


@dataclass
class Evidence:
    id: str
    kind: str                       # trace_error | log | code | skill_finding | order_data
    summary: str
    trace_id: str | None = None
    error_node: str | None = None
    code_location: str | None = None

    order_no: str | None = None
    source: str | None = None
    observed_at: str | None = None

    @property
    def is_strong(self) -> bool:
        """强证据：带 traceId / 报错节点 / 代码位置，或 skill 的确定性校验结论。"""
        return bool(
            self.kind in ("skill_finding", "order_data", "trace_error")
            or (self.kind == "mq_result" and ('"failed"' in self.summary.lower()))
            or (self.kind == "log" and self.summary.startswith("[ERROR]"))
        )


    def to_dict(self) -> dict:
        return asdict(self)

    def brief(self) -> str:
        extra = []
        if self.trace_id:
            extra.append(f"trace={self.trace_id}")
        if self.error_node:
            extra.append(f"node={self.error_node}")
        if self.code_location:
            extra.append(f"code={self.code_location}")
        tail = f" ({', '.join(extra)})" if extra else ""
        return f"{self.id} [{self.kind}]{tail}: {self.summary}"


class IdGen:
    """按已有证据数量生成递增的 E1、E2……"""

    def __init__(self, start: int = 0):
        self.n = start

    def __call__(self) -> str:
        self.n += 1
        return f"E{self.n}"
