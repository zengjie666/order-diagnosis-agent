"""大模型结构化输出的数据结构。"""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class PlanStep(BaseModel):
    kind: Literal["tool", "skill"]
    name: str = Field(description="工具名或 skill 名，必须来自可用列表")
    args_json: str = Field("{}", description="参数，JSON 字符串")


class EvidencePlan(BaseModel):
    done: bool = Field(description="证据已足够，可以下结论")
    reason: str = ""
    case_ids: list[str] = Field(default_factory=list, description="本轮参考的历史案例编号")
    steps: list[PlanStep] = Field(default_factory=list, max_length=3)


class Conclusion(BaseModel):
    root_cause: str
    location: str = ""
    solution: str
    cited_evidence_ids: list[str] = Field(default_factory=list, description="引用的证据编号，如 E1")
    confidence: float = 0.5
