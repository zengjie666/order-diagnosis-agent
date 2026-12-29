"""规则优先的意图识别：高置信度直接返回，不花模型调用。"""
from __future__ import annotations

import re

ORDER_NO_RE = re.compile(r"(?<!\d)\d{12,20}(?!\d)")
QUERY_WORDS = ("查询", "查一下", "查下", "详情", "物流", "金额", "时效", "状态")
DIAG_WORDS = ("为什么", "异常", "失败", "没有", "没", "不", "卡", "超时", "报错", "排查", "错", "丢", "重复", "未", "怎么回事")
REPORT_WORDS = ("日报", "周报", "报告")
KB_WORDS = ("SOP", "sop", "流程", "规范", "规则", "怎么处理", "如何")


def extract_order_no(text: str) -> str | None:
    m = ORDER_NO_RE.search(text or "")
    return m.group(0) if m else None


def rule_classify(text: str) -> tuple[str, float, str | None]:
    """返回 (意图, 置信度, 订单号)。"""
    text = (text or "").strip()
    order_no = extract_order_no(text)
    if any(w in text for w in REPORT_WORDS):
        return "generate_report", 0.9, order_no
    if order_no:
        if any(w in text for w in DIAG_WORDS):
            return "diagnose", 0.85, order_no
        if len(text.replace(order_no, "").strip()) <= 2 or any(w in text for w in QUERY_WORDS):
            return "order_query", 0.9, order_no
        return "diagnose", 0.6, order_no
    if any(w in text for w in KB_WORDS):
        return "kb_qa", 0.6, None
    if any(w in text for w in DIAG_WORDS):
        return "diagnose", 0.5, None
    return "chitchat", 0.4, None
