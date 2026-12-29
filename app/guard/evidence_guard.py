"""证据守卫：没有证据不下结论。"""
from __future__ import annotations

from dataclasses import dataclass, field

from app.core.evidence import Evidence


@dataclass
class GuardResult:
    ok: bool
    reason: str
    cited: list[Evidence] = field(default_factory=list)


def check(cited_ids: list[str], evidence: list[Evidence]) -> GuardResult:
    if not cited_ids:
        return GuardResult(False, "no_citation")
    index = {e.id: e for e in evidence}
    unknown = [i for i in cited_ids if i not in index]
    if unknown:
        return GuardResult(False, f"unknown_evidence:{','.join(unknown)}")
    cited = [index[i] for i in cited_ids]
    if not any(e.is_strong for e in cited):
        return GuardResult(False, "weak_evidence", cited)
    return GuardResult(True, "ok", cited)
