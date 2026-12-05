from __future__ import annotations

import sqlite3
import threading
from contextlib import contextmanager
from typing import Iterator
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@dataclass(slots=True)
class ChatRecord:
    id: str
    title: str
    created_at: str
    updated_at: str
    model: str
    mode: str = "assistant"


@dataclass(slots=True)
class MessageRecord:
    id: int
    chat_id: str
    role: str
    content: str
    created_at: str
    image_path: str | None = None


class ChatStore:
    """SQLite chat history with WAL, transactions and a process-local lock."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(path), check_same_thread=False, timeout=15)
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            self._conn.execute("PRAGMA journal_mode=WAL")
            self._conn.execute("PRAGMA synchronous=NORMAL")
            self._conn.execute("PRAGMA foreign_keys=ON")
            self._conn.execute("PRAGMA busy_timeout=5000")
            # Keep hot chat/history pages in SQLite's bounded page cache. 8 MiB
            # is modest for the target 16 GiB RAM machine and avoids repeated
            # disk reads during conversation rendering.
            self._conn.execute("PRAGMA cache_size=-8192")
            self._conn.execute("PRAGMA temp_store=MEMORY")
            self._conn.execute("PRAGMA mmap_size=67108864")
            self._conn.execute("PRAGMA wal_autocheckpoint=1000")
            self._conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS chats (
                    id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    model TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    chat_id TEXT NOT NULL REFERENCES chats(id) ON DELETE CASCADE,
                    role TEXT NOT NULL CHECK(role IN ('system','user','assistant')),
                    content TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    image_path TEXT
                );
                CREATE INDEX IF NOT EXISTS idx_messages_chat_created
                    ON messages(chat_id, created_at, id);
                CREATE INDEX IF NOT EXISTS idx_chats_updated
                    ON chats(updated_at DESC);
                """
            )
            self._conn.commit()
            from .migrations import apply_migrations
            apply_migrations(self._conn)

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        """Public transaction boundary shared by chat and learning repositories."""
        with self._lock, self._conn:
            yield self._conn

    def create_chat(self, model: str, title: str = "Новый чат", mode: str = "assistant") -> ChatRecord:
        selected_mode = str(mode).lower()
        if selected_mode not in {"assistant", "programming", "english"}:
            raise ValueError(f"Unsupported chat mode: {mode}")
        now = utc_now()
        record = ChatRecord(uuid4().hex, title.strip() or "Новый чат", now, now, model, selected_mode)
        with self._lock, self._conn:
            self._conn.execute(
                "INSERT INTO chats(id,title,created_at,updated_at,model,mode) VALUES(?,?,?,?,?,?)",
                (record.id, record.title, record.created_at, record.updated_at, record.model, record.mode),
            )
        return record

    def add_message(self, chat_id: str, role: str, content: str, image_path: str | None = None) -> int:
        if role not in {"system", "user", "assistant"}:
            raise ValueError(f"Unsupported message role: {role}")
        now = utc_now()
        with self._lock, self._conn:
            cur = self._conn.execute(
                "INSERT INTO messages(chat_id,role,content,created_at,image_path) VALUES(?,?,?,?,?)",
                (chat_id, role, content, now, image_path),
            )
            self._conn.execute("UPDATE chats SET updated_at=? WHERE id=?", (now, chat_id))
            if role == "user":
                row = self._conn.execute("SELECT title FROM chats WHERE id=?", (chat_id,)).fetchone()
                if row and row["title"] == "Новый чат" and content.strip():
                    title = " ".join(content.strip().split())[:52]
                    self._conn.execute("UPDATE chats SET title=? WHERE id=?", (title, chat_id))
            return int(cur.lastrowid)

    def update_message(self, message_id: int, content: str) -> None:
        with self._lock, self._conn:
            self._conn.execute("UPDATE messages SET content=? WHERE id=?", (content, message_id))

    def get_messages(self, chat_id: str) -> list[MessageRecord]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT id,chat_id,role,content,created_at,image_path FROM messages "
                "WHERE chat_id=? ORDER BY id ASC", (chat_id,)
            ).fetchall()
        return [MessageRecord(**dict(row)) for row in rows]

    def get_chat(self, chat_id: str) -> ChatRecord | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT id,title,created_at,updated_at,model,mode FROM chats WHERE id=?", (chat_id,)
            ).fetchone()
        return ChatRecord(**dict(row)) if row else None

    def list_chats(self, limit: int = 100, *, mode: str | None = None) -> list[ChatRecord]:
        with self._lock:
            if mode:
                rows = self._conn.execute(
                    "SELECT id,title,created_at,updated_at,model,mode FROM chats WHERE mode=? "
                    "ORDER BY updated_at DESC LIMIT ?", (mode, max(1, min(limit, 500)))
                ).fetchall()
            else:
                rows = self._conn.execute(
                    "SELECT id,title,created_at,updated_at,model,mode FROM chats "
                    "ORDER BY updated_at DESC LIMIT ?", (max(1, min(limit, 500)),)
                ).fetchall()
        return [ChatRecord(**dict(row)) for row in rows]

    def update_chat_model(self, chat_id: str, model: str) -> None:
        with self._lock, self._conn:
            self._conn.execute("UPDATE chats SET model=?, updated_at=? WHERE id=?", (model, utc_now(), chat_id))

    def delete_chat(self, chat_id: str) -> None:
        with self._lock, self._conn:
            self._conn.execute("DELETE FROM chats WHERE id=?", (chat_id,))

    def close(self) -> None:
        with self._lock:
            if self._conn is None:
                return
            try:
                self._conn.execute("PRAGMA optimize")
                self._conn.execute("PRAGMA wal_checkpoint(PASSIVE)")
            finally:
                self._conn.close()
                self._conn = None
