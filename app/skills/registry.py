"""Skill 能力：目录化、自描述、按需加载。

每个 skill 是 skills/<name>/ 下的一个目录：
  SKILL.md  frontmatter 写 name、description、auto；正文是给人和模型看的说明
  run.py    实现 async def run(ctx) -> SkillResult
auto=true 的 skill 是廉价的确定性校验，诊断开始时自动执行；其余由规划器按需选择。
"""
from __future__ import annotations

import importlib.util
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Awaitable, Callable

from app.core.evidence import Evidence
from app.core.frontmatter import parse_frontmatter


@dataclass
class SkillMeta:
    name: str
    description: str
    auto: bool
    path: Path


@dataclass
class SkillContext:
    order: dict
    call_tool: Callable[[str, dict], Awaitable[Any]]
    now: datetime = field(default_factory=datetime.now)


@dataclass
class SkillResult:
    name: str
    passed: bool
    findings: list[str] = field(default_factory=list)
    evidence: list[Evidence] = field(default_factory=list)


class SkillRegistry:
    def __init__(self, root: str | Path):
        self.root = Path(root)
        self._metas: dict[str, SkillMeta] = {}
        self.reload()

    def reload(self) -> None:
        self._metas.clear()
        for md in sorted(self.root.glob("*/SKILL.md")):
            meta, _ = parse_frontmatter(md.read_text(encoding="utf-8"))
            name = meta.get("name") or md.parent.name
            self._metas[name] = SkillMeta(
                name=name, description=meta.get("description", ""),
                auto=bool(meta.get("auto", False)), path=md.parent,
            )

    def list(self) -> list[SkillMeta]:
        return list(self._metas.values())

    def get(self, name: str) -> SkillMeta:
        return self._metas[name]

    def _load(self, meta: SkillMeta):
        spec = importlib.util.spec_from_file_location(f"skill_{meta.path.name.replace('-', '_')}", meta.path / "run.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod

    async def run(self, name: str, ctx: SkillContext, make_id: Callable[[], str]) -> SkillResult:
        meta = self.get(name)
        result: SkillResult = await self._load(meta).run(ctx)
        for ev in result.evidence:          # 统一由调用方分配证据编号
            ev.id = make_id()
        return result
