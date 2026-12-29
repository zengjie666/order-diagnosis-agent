"""Propagate task identity through nested skills and MCP calls."""
from contextvars import ContextVar

from app.diagnosis.store import DiagnosisStore

tool_context: ContextVar[tuple[DiagnosisStore, str, str | None] | None] = ContextVar("tool_context", default=None)
