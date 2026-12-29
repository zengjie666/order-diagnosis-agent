"""Bound memory summaries before injecting them into model prompts."""
import json

from app.core.config import settings


def bounded_context(cases: list[dict], facts: dict, summary: str = "") -> str:
    # UTF-8 bytes provide a conservative upper bound for the token budget.
    budget = max(0, settings.memory_token_budget)
    parts = []
    recent = [{"recent_dialogue": summary[-600:]}] if summary else []
    for item in [*recent, *cases, *({"preference": k, "value": v["value"]} for k, v in facts.items())]:
        text = json.dumps(item, ensure_ascii=False)
        size = len(text.encode("utf-8")) + 1
        if size <= budget:
            parts.append(text)
            budget -= size
    return "\n".join(parts)
