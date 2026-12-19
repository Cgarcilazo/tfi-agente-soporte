"""Persistent memory (SQLite): conversations, human decisions and closed cases per client.

The LangGraph checkpointer keeps the execution state of each thread (to resume after
an approval). This module keeps what survives across conversations: past cases of a
client and the audit of every approval.
"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from threading import Lock
from typing import Any

SCHEMA = """
CREATE TABLE IF NOT EXISTS conversations (
    thread_id TEXT PRIMARY KEY,
    document_id TEXT,
    client_id INTEGER,
    status TEXT NOT NULL,
    resolution TEXT,
    summary TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS approvals (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    thread_id TEXT NOT NULL,
    action_id TEXT NOT NULL,
    tool TEXT NOT NULL,
    proposed_args TEXT NOT NULL,
    final_args TEXT,
    decision TEXT NOT NULL,
    reviewer TEXT NOT NULL,
    comment TEXT,
    decided_at TEXT NOT NULL
);
"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class CaseMemory:
    def __init__(self, db_path: Path):
        Path(db_path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(db_path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._lock = Lock()
        with self._lock:
            self._conn.executescript(SCHEMA)

    def upsert_conversation(self, thread_id: str, **fields: Any) -> None:
        with self._lock:
            row = self._conn.execute("SELECT thread_id FROM conversations WHERE thread_id = ?", (thread_id,)).fetchone()
            if row is None:
                self._conn.execute(
                    "INSERT INTO conversations (thread_id, document_id, client_id, status, resolution, summary, created_at, updated_at)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    (thread_id, fields.get("document_id"), fields.get("client_id"), fields.get("status", "running"),
                     fields.get("resolution"), fields.get("summary"), _now(), _now()),
                )
            else:
                allowed = {"document_id", "client_id", "status", "resolution", "summary"}
                updates = {k: v for k, v in fields.items() if k in allowed and v is not None}
                if updates:
                    sets = ", ".join(f"{k} = ?" for k in updates)
                    self._conn.execute(
                        f"UPDATE conversations SET {sets}, updated_at = ? WHERE thread_id = ?",
                        (*updates.values(), _now(), thread_id),
                    )
            self._conn.commit()

    def conversations(self, status: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
        query = "SELECT * FROM conversations"
        params: tuple = ()
        if status:
            query += " WHERE status = ?"
            params = (status,)
        query += " ORDER BY updated_at DESC LIMIT ?"
        with self._lock:
            rows = self._conn.execute(query, (*params, limit)).fetchall()
        return [dict(r) for r in rows]

    def previous_cases(self, client_id: int, exclude_thread: str | None = None, limit: int = 3) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT resolution, summary, updated_at FROM conversations"
                " WHERE client_id = ? AND status = 'completed' AND thread_id != ?"
                " ORDER BY updated_at DESC LIMIT ?",
                (client_id, exclude_thread or "", limit),
            ).fetchall()
        return [dict(r) for r in rows]

    def record_approval(self, thread_id: str, action_id: str, tool: str, proposed_args: dict, final_args: dict | None,
                        decision: str, reviewer: str, comment: str | None) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT INTO approvals (thread_id, action_id, tool, proposed_args, final_args, decision, reviewer, comment, decided_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (thread_id, action_id, tool, json.dumps(proposed_args, ensure_ascii=False),
                 json.dumps(final_args, ensure_ascii=False) if final_args is not None else None,
                 decision, reviewer, comment, _now()),
            )
            self._conn.commit()

    def approvals(self, thread_id: str) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute("SELECT * FROM approvals WHERE thread_id = ? ORDER BY id", (thread_id,)).fetchall()
        return [dict(r) for r in rows]
