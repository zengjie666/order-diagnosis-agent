"""诊断记录：用于日报等内容生成任务（内存实现，生产可换成数据库）。"""
from __future__ import annotations

import time
from dataclasses import asdict, dataclass, field


@dataclass
class DiagnosisRecord:
    order_no: str
    outcome: str                 # resolved | asked_symptoms | handoff
    root_cause: str = ""
    cited: list[str] = field(default_factory=list)
    prompt_versions: dict = field(default_factory=dict)
    ts: float = field(default_factory=time.time)

    def to_dict(self) -> dict:
        return asdict(self)


class RecordStore:
    def __init__(self):
        self._items: list[DiagnosisRecord] = []

    def add(self, rec: DiagnosisRecord) -> None:
        self._items.append(rec)

    def recent(self, hours: float = 24) -> list[DiagnosisRecord]:
        cutoff = time.time() - hours * 3600
        return [r for r in self._items if r.ts >= cutoff]
