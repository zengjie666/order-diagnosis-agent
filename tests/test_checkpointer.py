import tempfile
import unittest
from pathlib import Path

from langgraph.graph import END, START, StateGraph
from typing import TypedDict

from app.graph.checkpointer import open_checkpointer


class State(TypedDict):
    value: str


class CheckpointTests(unittest.IsolatedAsyncioTestCase):
    async def test_persistence_and_thread_isolation(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = str(Path(tmp) / "checkpoints.sqlite3")
            async with open_checkpointer(path) as saver:
                builder = StateGraph(State)
                builder.add_node("echo", lambda s: {"value": s["value"] + "!"})
                builder.add_edge(START, "echo")
                builder.add_edge("echo", END)
                graph = builder.compile(checkpointer=saver)
                for tid in ("one", "two"):
                    await graph.ainvoke({"value": tid}, {"configurable": {"thread_id": tid}},
                                        durability="sync")
            async with open_checkpointer(path) as saver:
                graph = builder.compile(checkpointer=saver)
                for tid in ("one", "two"):
                    state = await graph.aget_state({"configurable": {"thread_id": tid}})
                    self.assertEqual(state.values["value"], tid + "!")
