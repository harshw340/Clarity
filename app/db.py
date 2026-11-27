"""SQLite persistence layer.

A short-lived connection is opened per unit of work. WAL mode keeps reads cheap and
survives crashes; foreign keys are enforced. All timestamps are UTC ISO-8601 strings.
"""
from __future__ import annotations

import json
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator

SCHEMA = """
CREATE TABLE IF NOT EXISTS conversations (
    id          TEXT PRIMARY KEY,
    title       TEXT NOT NULL,
    pinned      INTEGER NOT NULL DEFAULT 0,
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS messages (
    seq              INTEGER PRIMARY KEY AUTOINCREMENT,
    id               TEXT NOT NULL UNIQUE,
    conversation_id  TEXT NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
    role             TEXT NOT NULL CHECK (role IN ('user','assistant')),
    kind             TEXT NOT NULL DEFAULT 'normal' CHECK (kind IN ('normal','improved')),
    parent_id        TEXT,            -- improved answer -> the answer it improves
    question_id      TEXT,            -- assistant message -> the user message it answers
    content          TEXT NOT NULL DEFAULT '',
    status           TEXT NOT NULL DEFAULT 'complete',  -- streaming|complete|error|stopped
    topic            TEXT,
    research_mode    TEXT,
    research_used    INTEGER NOT NULL DEFAULT 0,
    research_note    TEXT,
    followups        TEXT,            -- JSON list
    verification     TEXT,            -- JSON object
    examples_used    INTEGER NOT NULL DEFAULT 0,
    error            TEXT,
    created_at       TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_messages_conv ON messages(conversation_id, seq);

CREATE TABLE IF NOT EXISTS sources (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    message_id   TEXT NOT NULL REFERENCES messages(id) ON DELETE CASCADE,
    idx          INTEGER NOT NULL,
    title        TEXT NOT NULL,
    url          TEXT NOT NULL,
    domain       TEXT NOT NULL,
    snippet      TEXT,
    published    TEXT,
    reliability  TEXT NOT NULL DEFAULT 'medium',
    reliability_score REAL NOT NULL DEFAULT 0.5,
    fetched      INTEGER NOT NULL DEFAULT 0,
    retrieved_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_sources_msg ON sources(message_id);

CREATE TABLE IF NOT EXISTS feedback (
    message_id  TEXT PRIMARY KEY REFERENCES messages(id) ON DELETE CASCADE,
    rating      TEXT NOT NULL CHECK (rating IN ('good','bad')),
    reasons     TEXT NOT NULL DEFAULT '[]',
    comment     TEXT NOT NULL DEFAULT '',
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS best_answers (
    id               TEXT PRIMARY KEY,
    message_id       TEXT UNIQUE REFERENCES messages(id) ON DELETE SET NULL,
    conversation_id  TEXT REFERENCES conversations(id) ON DELETE SET NULL,
    question         TEXT NOT NULL,
    answer           TEXT NOT NULL,
    context          TEXT NOT NULL DEFAULT '',   -- short recap of preceding conversation
    category         TEXT NOT NULL,
    quality_score    REAL NOT NULL DEFAULT 1.0,
    times_used       INTEGER NOT NULL DEFAULT 0,
    helped_count     INTEGER NOT NULL DEFAULT 0,
    research_used    INTEGER NOT NULL DEFAULT 0,
    is_improved      INTEGER NOT NULL DEFAULT 0,
    sources          TEXT NOT NULL DEFAULT '[]',
    created_at       TEXT NOT NULL,
    updated_at       TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS corrections (
    id                  TEXT PRIMARY KEY,
    message_id          TEXT UNIQUE REFERENCES messages(id) ON DELETE SET NULL,
    improved_message_id TEXT REFERENCES messages(id) ON DELETE SET NULL,
    conversation_id     TEXT REFERENCES conversations(id) ON DELETE SET NULL,
    question            TEXT NOT NULL,
    bad_answer          TEXT NOT NULL,
    criticism           TEXT NOT NULL DEFAULT '',
    reasons             TEXT NOT NULL DEFAULT '[]',
    weaknesses          TEXT NOT NULL DEFAULT '[]',
    improved_answer     TEXT,
    category            TEXT NOT NULL,
    times_used          INTEGER NOT NULL DEFAULT 0,
    created_at          TEXT NOT NULL,
    updated_at          TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS retrieval_log (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    message_id    TEXT NOT NULL REFERENCES messages(id) ON DELETE CASCADE,
    example_type  TEXT NOT NULL CHECK (example_type IN ('best_answer','correction')),
    example_id    TEXT NOT NULL,
    similarity    REAL NOT NULL,
    created_at    TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_retrieval_msg ON retrieval_log(message_id);

CREATE TABLE IF NOT EXISTS attachments (
    id               TEXT PRIMARY KEY,
    message_id       TEXT REFERENCES messages(id) ON DELETE CASCADE,
    filename         TEXT NOT NULL,
    mime             TEXT NOT NULL,
    size             INTEGER NOT NULL,
    text             TEXT NOT NULL,
    created_at       TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS settings (
    key    TEXT PRIMARY KEY,
    value  TEXT NOT NULL
);
"""


def utcnow() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def new_id() -> str:
    return uuid.uuid4().hex


class Database:
    def __init__(self, path: str):
        self.path = path
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.init()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path, timeout=15)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA journal_mode = WAL")
        conn.execute("PRAGMA synchronous = NORMAL")
        return conn

    def init(self) -> None:
        with self.session() as conn:
            conn.executescript(SCHEMA)

    @contextmanager
    def session(self) -> Iterator[sqlite3.Connection]:
        conn = self._connect()
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()


def jloads(value, default):
    if value in (None, ""):
        return default
    try:
        return json.loads(value)
    except (TypeError, ValueError):
        return default


def jdumps(value) -> str:
    return json.dumps(value, ensure_ascii=False)
