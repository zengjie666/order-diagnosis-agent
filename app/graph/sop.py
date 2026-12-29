"""Load executable SOP configuration from Markdown front matter."""
from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from app.core.config import settings
from app.core.frontmatter import parse_frontmatter


class FixedStep(BaseModel):
    kind: Literal["tool", "skill"]
    name: str
    args: dict = Field(default_factory=dict)
    when: dict[str, str] = Field(default_factory=dict)


class SopConfig(BaseModel):
    id: str
    scenario: str
    order_status: str = "ANY"
    required_steps: list[FixedStep] = Field(default_factory=list)
    allowed_tools: list[str] = Field(default_factory=list)
    version: str = "v1"


def load_sop(source: str) -> SopConfig:
    root = Path(settings.knowledge_dir).resolve()
    path = (root / source).resolve()
    if not path.is_relative_to(root):
        raise ValueError("SOP source outside knowledge directory")
    meta, _ = parse_frontmatter(path.read_text(encoding="utf-8"))
    return SopConfig.model_validate(meta)
