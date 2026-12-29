"""解析 Markdown 头部的 YAML frontmatter，SOP 与 Skill 共用。"""
from __future__ import annotations

import re

import yaml

_FM = re.compile(r"\A---\s*\n(.*?)\n---\s*\n?(.*)\Z", re.S)


def parse_frontmatter(text: str) -> tuple[dict, str]:
    m = _FM.match(text)
    if not m:
        return {}, text
    return (yaml.safe_load(m.group(1)) or {}), m.group(2)
