import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path

from .config import settings


SCHEMA = """
PRAGMA journal_mode=WAL;
PRAGMA foreign_keys=ON;

CREATE TABLE IF NOT EXISTS conversations (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    title TEXT NOT NULL DEFAULT 'New conversation',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    conversation_id TEXT NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
    role TEXT NOT NULL CHECK(role IN ('user','assistant','system')),
    content TEXT NOT NULL,
    generation_version INTEGER,
    provider TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_messages_conversation
ON messages(conversation_id, id);

CREATE TABLE IF NOT EXISTS instruction_heads (
    conversation_id TEXT PRIMARY KEY REFERENCES conversations(id) ON DELETE CASCADE,
    version INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS action_heads (
    conversation_id TEXT NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
    logical_key TEXT NOT NULL,
    revision INTEGER NOT NULL,
    PRIMARY KEY(conversation_id, logical_key)
);

CREATE TABLE IF NOT EXISTS actions (
    id TEXT PRIMARY KEY,
    conversation_id TEXT NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
    logical_key TEXT NOT NULL,
    revision INTEGER NOT NULL,
    description TEXT NOT NULL,
    due_at TEXT NOT NULL,
    status TEXT NOT NULL CHECK(status IN ('scheduled','cancelled','triggered','failed')),
    idempotency_key TEXT NOT NULL UNIQUE,
    source_instruction_version INTEGER NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_actions_due
ON actions(status, due_at);

CREATE TABLE IF NOT EXISTS memories (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id TEXT NOT NULL,
    memory_key TEXT NOT NULL,
    value TEXT NOT NULL,
    category TEXT NOT NULL DEFAULT 'profile',
    embedding TEXT,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(user_id, memory_key)
);
"""


class Database:

    def __init__(self, path: str | None = None):
        self.path = path or settings.database_path
        Path(self.path).parent.mkdir(parents=True, exist_ok=True)

        # Initialize schema and close the connection automatically.
        with self.connection() as conn:
            conn.executescript(SCHEMA)

    def connect(self):
        conn = sqlite3.connect(
            self.path,
            timeout=10,
            isolation_level=None,
            check_same_thread=False
        )
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("PRAGMA busy_timeout=10000")
        return conn

    @contextmanager
    def connection(self):
        """Open a database connection and always close it after the operation."""
        conn = self.connect()
        try:
            yield conn
        finally:
            conn.close()

    @contextmanager
    def transaction(self):
        """Manage a write transaction safely."""
        conn = self.connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def ensure_conversation(self, conversation_id: str, user_id: str):
        with self.transaction() as c:
            c.execute(
                "INSERT OR IGNORE INTO conversations(id,user_id) VALUES(?,?)",
                (conversation_id, user_id)
            )
            c.execute(
                "INSERT OR IGNORE INTO instruction_heads(conversation_id,version) VALUES(?,0)",
                (conversation_id,)
            )

    def begin_instruction(
        self,
        conversation_id: str,
        user_id: str,
        content: str
    ) -> int:
        with self.transaction() as c:
            c.execute(
                "INSERT OR IGNORE INTO conversations(id,user_id) VALUES(?,?)",
                (conversation_id, user_id)
            )
            c.execute(
                "INSERT OR IGNORE INTO instruction_heads(conversation_id,version) VALUES(?,0)",
                (conversation_id,)
            )
            c.execute(
                "UPDATE instruction_heads SET version=version+1 WHERE conversation_id=?",
                (conversation_id,)
            )
            version = c.execute(
                "SELECT version FROM instruction_heads WHERE conversation_id=?",
                (conversation_id,)
            ).fetchone()[0]
            c.execute(
                """
                INSERT INTO messages(
                    conversation_id,
                    role,
                    content,
                    generation_version
                ) VALUES(?,?,?,?)
                """,
                (conversation_id, "user", content, version)
            )
            return int(version)

    def current_version(self, conversation_id: str) -> int:
        with self.connection() as c:
            row = c.execute(
                "SELECT version FROM instruction_heads WHERE conversation_id=?",
                (conversation_id,)
            ).fetchone()
            return int(row[0]) if row else 0

    def save_assistant_if_current(
        self,
        conversation_id: str,
        version: int,
        content: str,
        provider: str
    ) -> bool:
        with self.transaction() as c:
            row = c.execute(
                "SELECT version FROM instruction_heads WHERE conversation_id=?",
                (conversation_id,)
            ).fetchone()
            if not row or int(row[0]) != version:
                return False

            c.execute(
                """
                INSERT INTO messages(
                    conversation_id,
                    role,
                    content,
                    generation_version,
                    provider
                ) VALUES(?,?,?,?,?)
                """,
                (conversation_id, "assistant", content, version, provider)
            )
            return True

    def messages(self, conversation_id: str, limit: int = 50):
        """Return the latest persisted messages, including interrupted prompts."""
        with self.connection() as c:
            rows = c.execute(
                """
                SELECT id, role, content, generation_version, provider, created_at
                FROM messages
                WHERE conversation_id=?
                ORDER BY id DESC
                LIMIT ?
                """,
                (conversation_id, limit)
            ).fetchall()
            return [dict(r) for r in reversed(rows)]

    def generation_history(
        self,
        conversation_id: str,
        current_version: int,
        limit: int = 24
    ):
        """
        Build model context from completed exchanges plus the current prompt.

        User messages from interrupted/superseded generations are excluded:
        they have no persisted assistant response for the same generation_version.
        The current user message is included even though its response is not
        complete yet.
        """
        with self.connection() as c:
            rows = c.execute(
                """
                SELECT
                    m.id,
                    m.role,
                    m.content,
                    m.generation_version,
                    m.provider,
                    m.created_at
                FROM messages AS m
                WHERE m.conversation_id = ?
                  AND (
                    m.role = 'assistant'
                    OR (
                        m.role = 'user'
                        AND (
                            m.generation_version = ?
                            OR EXISTS (
                                SELECT 1
                                FROM messages AS a
                                WHERE a.conversation_id = m.conversation_id
                                  AND a.role = 'assistant'
                                  AND a.generation_version = m.generation_version
                            )
                        )
                    )
                  )
                ORDER BY m.id DESC
                LIMIT ?
                """,
                (conversation_id, current_version, limit)
            ).fetchall()
            return [dict(r) for r in reversed(rows)]

    def actions(self, conversation_id: str | None = None):
        with self.connection() as c:
            if conversation_id:
                rows = c.execute(
                    """
                    SELECT *
                    FROM actions
                    WHERE conversation_id=?
                    ORDER BY created_at DESC
                    """,
                    (conversation_id,)
                ).fetchall()
            else:
                rows = c.execute(
                    """
                    SELECT *
                    FROM actions
                    ORDER BY created_at DESC
                    """
                ).fetchall()
            return [dict(r) for r in rows]

    def memories(self, user_id: str):
        with self.connection() as c:
            rows = c.execute(
                """
                SELECT id, user_id, memory_key, value, category, updated_at
                FROM memories
                WHERE user_id=?
                ORDER BY updated_at DESC
                """,
                (user_id,)
            ).fetchall()
            return [dict(r) for r in rows]
