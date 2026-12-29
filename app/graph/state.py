from __future__ import annotations

from typing import TypedDict


class AgentState(TypedDict, total=False):
    resume_message: str
    session_summary: str
    user_id: str
    session_id: str
    deadline: float
    sop_config: dict
    fixed_progress: list[dict]
    observations: list[dict]
    used_case_ids: list[str]
    memories: list[dict]
    preferences: dict
    termination_reason: str
    contact: dict
    report: dict
    task_id: str
    conclusion_attempts: int
    request_id: str
    user_text: str
    order_no: str | None
    symptom: str | None
    asked_symptoms: bool            # 会话里是否已经追问过症状（来自会话存储）
    intent: str
    intent_source: str
    order: dict | None
    sop_hits: list[dict]
    evidence: list[dict]
    plan: dict
    plan_done: bool
    tool_rounds: int
    conclusion: dict | None
    guard_ok: bool
    guard_reason: str
    finished: bool
    answer: str
    outcome: str                    # query | resolved | asked_symptoms | handoff | ...
    followup_job: dict | None
    prompt_versions: dict
    trace: list[str]
