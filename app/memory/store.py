"""Structured memory and session lifecycle for the local application."""
from __future__ import annotations

import json
import sqlite3
import time
import uuid
from contextlib import contextmanager
from pathlib import Path

from app.core.config import settings


class SessionStore:
    def __init__(self):
        self._items: dict[str, tuple[float, dict]] = {}

    def cleanup(self):
        now = time.time()
        for k, (updated, _) in list(self._items.items()):
            if now - updated > settings.session_idle_s:
                del self._items[k]
    def get(self, key: str) -> dict:
        self.cleanup()
        return dict(self._items.get(key, (time.time(), {}))[1])

    def put(self, key: str, value: dict) -> None:
        self._items[key] = (time.time(), dict(value))


class MemoryStore:
    def __init__(self, path: str = settings.memory_db):
        self.path = path
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        with self.db() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS tasks (
                    id TEXT PRIMARY KEY, session_id TEXT, updated REAL, data TEXT);
                CREATE TABLE IF NOT EXISTS facts (
                    user_id TEXT, key TEXT, value TEXT, source TEXT, version INTEGER,
                    updated REAL, PRIMARY KEY(user_id, key));
                CREATE TABLE IF NOT EXISTS cases (
                    id TEXT PRIMARY KEY, fingerprint TEXT UNIQUE, status TEXT,
                    updated REAL, data TEXT, indexed INTEGER DEFAULT 0);
                CREATE TABLE IF NOT EXISTS uses (
                    task_id TEXT, case_id TEXT, used REAL, PRIMARY KEY(task_id, case_id));
            """)
        self.cleanup()

    @contextmanager
    def db(self):
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    def cleanup(self):
        cutoff = time.time() - settings.task_retention_days * 86400
        with self.db() as db:
            db.execute("DELETE FROM uses WHERE task_id IN (SELECT id FROM tasks WHERE updated < ?)", (cutoff,))
            db.execute("DELETE FROM tasks WHERE updated < ?", (cutoff,))

    def save_task(self, task_id: str, session_id: str, state: dict):
        with self.db() as db:
            db.execute("INSERT OR REPLACE INTO tasks VALUES (?, ?, ?, ?)",
                       (task_id, session_id, time.time(), json.dumps(state, ensure_ascii=False)))
        self.cleanup()

    def task(self, task_id: str):
        with self.db() as db:
            row = db.execute("SELECT data FROM tasks WHERE id=?", (task_id,)).fetchone()
        return json.loads(row["data"]) if row else None

    def facts(self, user_id: str) -> dict:
        if not user_id:
            return {}
        with self.db() as db:
            rows = db.execute("SELECT key,value,source,version,updated FROM facts WHERE user_id=?",
                              (user_id,)).fetchall()
        return {r["key"]: {"value": json.loads(r["value"]), "source": r["source"],
                           "version": r["version"], "updated": r["updated"]} for r in rows}

    def set_fact(self, user_id: str, key: str, value: str, source: str, expected_version: int):
        if not user_id or key not in {"output_format", "language"} or not source.strip():
            raise ValueError("需要用户、支持的偏好字段和明确来源")
        choices = {"output_format": {"brief", "detailed"}, "language": {"zh-CN", "en-US"}}
        if value not in choices[key]:
            raise ValueError("不支持的偏好值")
        if len(value) > 200:
            raise ValueError("偏好内容过长")
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT version FROM facts WHERE user_id=? AND key=?", (user_id, key)).fetchone()
            version = row["version"] if row else 0
            if version != expected_version:
                raise ValueError("偏好版本已变化，请重新读取")
            db.execute("INSERT OR REPLACE INTO facts VALUES (?, ?, ?, ?, ?, ?)",
                       (user_id, key, json.dumps(value, ensure_ascii=False), source, version + 1, time.time()))
        return version + 1

    def delete_fact(self, user_id: str, key: str):
        with self.db() as db:
            db.execute("DELETE FROM facts WHERE user_id=? AND key=?", (user_id, key))

    def candidate(self, fingerprint: str, data: dict) -> str:
        with self.db() as db:
            db.execute("INSERT OR IGNORE INTO cases(id,fingerprint,status,updated,data) VALUES (?,?,?,?,?)",
                       (uuid.uuid4().hex, fingerprint, "candidate", time.time(),
                        json.dumps(data, ensure_ascii=False)))
            row = db.execute("SELECT id FROM cases WHERE fingerprint=?", (fingerprint,)).fetchone()
        return row["id"]

    def cases(self, status: str | None = None) -> list[dict]:
        with self.db() as db:
            rows = db.execute("SELECT * FROM cases" + (" WHERE status=?" if status else ""),
                              (status,) if status else ()).fetchall()
        return [{**json.loads(r["data"]), "id": r["id"], "status": r["status"],
                 "updated": r["updated"], "indexed": bool(r["indexed"])} for r in rows]

    def case_status(self, case_id: str, status: str, confirmation: str):
        if status not in {"active", "disabled"} or not confirmation.strip():
            raise ValueError("需要有效状态和确认来源")
        with self.db() as db:
            row = db.execute("SELECT data FROM cases WHERE id=?", (case_id,)).fetchone()
            if not row:
                raise KeyError(case_id)
            data = json.loads(row["data"])
            data["confirmation"] = confirmation
            data["confirmed_at"] = time.time()
            db.execute("UPDATE cases SET status=?,updated=?,data=?,indexed=0 WHERE id=?",
                       (status, time.time(), json.dumps(data, ensure_ascii=False), case_id))

    def indexed(self, case_id: str):
        with self.db() as db:
            db.execute("UPDATE cases SET indexed=1 WHERE id=? AND status='active'", (case_id,))

    def record_use(self, task_id: str, case_ids: list[str]):
        with self.db() as db:
            db.executemany("INSERT OR REPLACE INTO uses VALUES (?,?,?)",
                           [(task_id, cid, time.time()) for cid in case_ids])

    def delete_case(self, case_id: str):
        with self.db() as db:
            db.execute("DELETE FROM uses WHERE case_id=?", (case_id,))
            db.execute("DELETE FROM cases WHERE id=?", (case_id,))
