from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Awaitable, Callable

from app.prompts.registry import PromptRegistry
from app.skills.registry import SkillRegistry
from app.store.records import RecordStore


@dataclass
class Deps:
    hub: Any                                        # ToolHub（MCP 工具中心）
    skills: SkillRegistry
    prompts: PromptRegistry
    get_llm: Callable[[], Any] | None               # 没配置 API Key 时为 None
    search_sop: Callable[..., Awaitable[list]]
    records: RecordStore
    notifier: Any
    settings: Any
    memory: Any = None
    cases: Any = None

    def llm(self):
        if self.get_llm is None:
            raise RuntimeError("未配置 DEEPSEEK_API_KEY")
        return self.get_llm()
