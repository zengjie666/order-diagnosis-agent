"""Per-invocation execution budget, refreshed after a restart or user wait."""
import time
from contextvars import ContextVar

execution_deadline: ContextVar[float | None] = ContextVar("execution_deadline", default=None)


def deadline_for(state: dict) -> float:
    return execution_deadline.get() or state.get("deadline", float("inf"))
