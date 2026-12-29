"""SQLite task lifecycle and tool execution journal for a single-host deployment."""
from __future__ import annotations

import hashlib
import json
import sqlite3
import time
import uuid
from contextlib import contextmanager
from enum import StrEnum
from pathlib import Path


class TaskStatus(StrEnum):
    CREATED = "CREATED"
    QUEUED = "QUEUED"
    RUNNING = "RUNNING"
    WAITING_USER = "WAITING_USER"
    WAITING_MANUAL = "WAITING_MANUAL"
    SUCCESS = "SUCCESS"
    FAILED = "FAILED"
    TIMEOUT = "TIMEOUT"


class TaskConflict(Exception):
    """The task cannot be claimed in its current state."""


class DiagnosisStore:
    def __init__(self, path: str):
        self.path = path
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        with self.db() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS diagnosis_tasks (
                    task_id TEXT PRIMARY KEY, thread_id TEXT NOT NULL UNIQUE,
                    user_id TEXT, session_id TEXT, order_no TEXT,
                    status TEXT NOT NULL, stage TEXT, error TEXT, input_json TEXT NOT NULL,
                    created_at REAL NOT NULL, started_at REAL, finished_at REAL,
                    updated_at REAL NOT NULL, lease_owner TEXT, lease_until REAL
                );
                CREATE TABLE IF NOT EXISTS tool_calls (
                    tool_call_id TEXT PRIMARY KEY, task_id TEXT NOT NULL,
                    signature TEXT NOT NULL, tool_name TEXT NOT NULL,
                    args_json TEXT NOT NULL, status TEXT NOT NULL,
                    read_only INTEGER NOT NULL, attempts INTEGER NOT NULL DEFAULT 0,
                    idempotency_key TEXT,
                    result_json TEXT, error TEXT, started_at REAL, finished_at REAL,
                    UNIQUE(task_id, signature)
                );
                CREATE INDEX IF NOT EXISTS idx_tool_calls_task ON tool_calls(task_id);
            """)

    @contextmanager
    def db(self):
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    def create(self, task_id: str, user_id: str, session_id: str, order_no: str | None, initial: dict):
        now = time.time()
        with self.db() as db:
            db.execute("""INSERT INTO diagnosis_tasks
                (task_id,thread_id,user_id,session_id,order_no,status,stage,input_json,created_at,updated_at)
                VALUES (?,?,?,?,?,?,?,?,?,?)""",
                (task_id, str(uuid.uuid4()), user_id, session_id, order_no,
                 TaskStatus.CREATED, "created", json.dumps(initial, ensure_ascii=False), now, now))
        return self.get(task_id)

    def get(self, task_id: str) -> dict | None:
        with self.db() as db:
            row = db.execute("SELECT * FROM diagnosis_tasks WHERE task_id=?", (task_id,)).fetchone()
        return dict(row) if row else None

    def queue(self, task_id: str):
        with self.db() as db:
            db.execute("UPDATE diagnosis_tasks SET status='QUEUED',stage='queued',updated_at=? WHERE task_id=? AND status='CREATED'",
                       (time.time(), task_id))

    def claim(self, task_id: str, allowed: set[str], lease_s: int) -> str:
        now, owner = time.time(), uuid.uuid4().hex
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT status,lease_until FROM diagnosis_tasks WHERE task_id=?",
                             (task_id,)).fetchone()
            if not row or row["status"] not in allowed or (row["lease_until"] or 0) > now:
                raise TaskConflict("任务状态不允许执行，或任务正在运行")
            db.execute("""UPDATE diagnosis_tasks SET status=?,stage='running',error=NULL,
                started_at=COALESCE(started_at,?),finished_at=NULL,updated_at=?,
                lease_owner=?,lease_until=? WHERE task_id=?""",
                (TaskStatus.RUNNING, now, now, owner, now + lease_s, task_id))
            # A previous process may have stopped after sending a tool request.
            db.execute("""UPDATE tool_calls SET status='UNKNOWN',error='previous execution interrupted'
                WHERE task_id=? AND status='RUNNING'""", (task_id,))
        return owner

    def renew(self, task_id: str, owner: str, lease_s: int) -> bool:
        now = time.time()
        with self.db() as db:
            return db.execute("""UPDATE diagnosis_tasks SET lease_until=?,updated_at=?
                WHERE task_id=? AND lease_owner=? AND status='RUNNING' AND lease_until>?""",
                (now + lease_s, now, task_id, owner, now)).rowcount == 1

    def finish(self, task_id: str, owner: str, status: TaskStatus, stage: str, error: str | None = None):
        now = time.time()
        finished = None if status == TaskStatus.WAITING_USER else now
        with self.db() as db:
            n = db.execute("""UPDATE diagnosis_tasks SET status=?,stage=?,error=?,updated_at=?,
                finished_at=?,lease_owner=NULL,lease_until=NULL WHERE task_id=? AND lease_owner=?""",
                (status, stage, error, now, finished, task_id, owner)).rowcount
            if not n:
                raise TaskConflict("任务执行权已变更")

    def calls(self, task_id: str) -> list[dict]:
        with self.db() as db:
            return [dict(r) for r in db.execute(
                "SELECT * FROM tool_calls WHERE task_id=? ORDER BY started_at", (task_id,))]

    def begin_call(self, task_id: str, name: str, args: dict, read_only: bool, ttl: int,
                   owner: str | None = None) -> tuple[str, bool, object]:
        encoded = json.dumps(args, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        signature = hashlib.sha256((name + "\0" + encoded).encode()).hexdigest()
        now = time.time()
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            if owner:
                self._check_owner(db, task_id, owner)
            row = db.execute("SELECT * FROM tool_calls WHERE task_id=? AND signature=?",
                             (task_id, signature)).fetchone()
            if row:
                if row["status"] == "SUCCESS" and (not read_only or now - (row["finished_at"] or 0) <= ttl):
                    return row["tool_call_id"], True, json.loads(row["result_json"])
                if not read_only and row["status"] in {"RUNNING", "UNKNOWN"}:
                    raise TaskConflict("写调用结果未知，需要人工核实")
                if row["status"] == "RUNNING":
                    raise TaskConflict("相同工具调用正在执行")
                call_id = row["tool_call_id"]
                db.execute("""UPDATE tool_calls SET status='RUNNING',attempts=attempts+1,
                    started_at=?,finished_at=NULL,error=NULL,result_json=NULL WHERE tool_call_id=?""",
                    (now, call_id))
            else:
                call_id = str(uuid.uuid4())
                db.execute("""INSERT INTO tool_calls
                    (tool_call_id,task_id,signature,tool_name,args_json,status,read_only,attempts,started_at,idempotency_key)
                    VALUES (?,?,?,?,?,'RUNNING',?,1,?,?)""",
                    (call_id, task_id, signature, name, encoded, int(read_only), now,
                     None if read_only else call_id))
        return call_id, False, None

    @staticmethod
    def _check_owner(db, task_id: str, owner: str):
        row = db.execute("SELECT lease_owner,lease_until FROM diagnosis_tasks WHERE task_id=?",
                         (task_id,)).fetchone()
        if not row or row["lease_owner"] != owner or (row["lease_until"] or 0) <= time.time():
            raise TaskConflict("任务执行权已过期")

    def end_call(self, call_id: str, status: str, result=None, error: str | None = None,
                 owner: str | None = None):
        payload = json.dumps(result, ensure_ascii=False, default=str) if status == "SUCCESS" else None
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            if owner:
                row = db.execute("SELECT task_id FROM tool_calls WHERE tool_call_id=?", (call_id,)).fetchone()
                self._check_owner(db, row["task_id"], owner)
            db.execute("""UPDATE tool_calls SET status=?,result_json=?,error=?,finished_at=?
                WHERE tool_call_id=?""", (status, payload, error, time.time(), call_id))
