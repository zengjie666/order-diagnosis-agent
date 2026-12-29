"""意图识别：规则快路径 + 大模型结构化输出兜底。"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Callable, Literal

from pydantic import BaseModel, Field

from app.intent.rules import extract_order_no, rule_classify
from app.prompts.registry import PromptRegistry

log = logging.getLogger(__name__)
RULE_CONFIDENT = 0.85


class IntentOut(BaseModel):
    intent: Literal["order_query", "diagnose", "kb_qa", "generate_report", "chitchat"]
    order_no: str | None = Field(None, description="消息里的订单号，没有则为空")
    symptom: str | None = Field(None, description="用户描述的具体症状")
    confidence: float = 0.5


@dataclass
class IntentResult:
    intent: str
    order_no: str | None
    symptom: str | None
    confidence: float
    source: str                 # rule | llm
    prompt_version: str | None = None


async def classify(text: str, prompts: PromptRegistry, get_llm: Callable | None) -> IntentResult:
    intent, conf, order_no = rule_classify(text)
    if conf >= RULE_CONFIDENT or get_llm is None:
        return IntentResult(intent, order_no, None, conf, "rule")
    try:
        messages, version = prompts.messages("intent", text=text)
        llm = get_llm().with_structured_output(IntentOut)
        out: IntentOut = await llm.ainvoke(messages)
        return IntentResult(
            out.intent, out.order_no or order_no or extract_order_no(text),
            out.symptom, out.confidence, "llm", version,
        )
    except Exception as exc:  # 模型不可用时退回规则结果，不让整个请求失败
        log.warning("intent llm failed, fallback to rules: %s", exc)
        return IntentResult(intent, order_no, None, conf, "rule")
