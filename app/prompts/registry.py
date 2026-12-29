"""提示词工程管理：模板文件化、版本化，可按环境变量切换版本。

文件命名：<name>.<version>.yaml，例如 plan.v2.yaml。
激活版本优先级：环境变量 PROMPT_<NAME>_VERSION > active.yaml > 该模板最新版本。
调用时会返回“用了哪个版本”，写进诊断记录，方便回溯和对比效果。
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

import yaml
from jinja2 import Environment, StrictUndefined

_ENV = Environment(undefined=StrictUndefined, autoescape=False, trim_blocks=True, lstrip_blocks=True)


@dataclass(frozen=True)
class PromptTemplate:
    name: str
    version: str
    description: str
    system: str
    user: str

    def render(self, **variables) -> list[tuple[str, str]]:
        return [
            ("system", _ENV.from_string(self.system).render(**variables)),
            ("human", _ENV.from_string(self.user).render(**variables)),
        ]


class PromptRegistry:
    def __init__(self, root: str | Path):
        self.root = Path(root)
        self._items: dict[str, dict[str, PromptTemplate]] = {}
        self._active: dict[str, str] = {}
        self.reload()

    def reload(self) -> None:
        self._items.clear()
        for f in sorted(self.root.glob("*.yaml")):
            if f.name == "active.yaml":
                self._active = yaml.safe_load(f.read_text(encoding="utf-8")) or {}
                continue
            d = yaml.safe_load(f.read_text(encoding="utf-8"))
            tpl = PromptTemplate(
                name=d["name"], version=d["version"],
                description=d.get("description", ""),
                system=d["system"], user=d["user"],
            )
            self._items.setdefault(tpl.name, {})[tpl.version] = tpl

    def names(self) -> list[str]:
        return sorted(self._items)

    def versions(self, name: str) -> list[str]:
        return sorted(self._items[name])

    def active_version(self, name: str) -> str:
        env = os.environ.get(f"PROMPT_{name.upper()}_VERSION")
        if env and env in self._items[name]:
            return env
        if self._active.get(name) in self._items[name]:
            return self._active[name]
        return self.versions(name)[-1]

    def get(self, name: str, version: str | None = None) -> PromptTemplate:
        return self._items[name][version or self.active_version(name)]

    def messages(self, name: str, **variables) -> tuple[list[tuple[str, str]], str]:
        tpl = self.get(name)
        return tpl.render(**variables), tpl.version

    def describe(self) -> list[dict]:
        return [
            {"name": n, "active": self.active_version(n), "versions": self.versions(n)}
            for n in self.names()
        ]
