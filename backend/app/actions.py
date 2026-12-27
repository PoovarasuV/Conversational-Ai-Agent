from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
import hashlib
import re
import uuid

from .db import Database
from .config import settings


TIME_RE = re.compile(
    r"\b(?:at\s+)?(\d{1,2})(?::(\d{2}))?\s*(am|pm)\b"
    r"|\b(?:at\s+)?([01]?\d|2[0-3]):([0-5]\d)\b",
    re.I,
)

REMIND_RE = re.compile(
    r"\bremind me to\s+(.+?)\s+(?:at\s+)?"
    r"(\d{1,2})(?::(\d{2}))?\s*(am|pm)\b",
    re.I,
)


def _logical_key(description: str) -> str:
    return (
        re.sub(r"[^a-z0-9]+", "_", description.lower())
        .strip("_")[:100]
        or "reminder"
    )


class ActionService:

    def __init__(self, db: Database):
        self.db = db

    def _due(
        self,
        hour: int,
        minute: int,
        meridiem: str | None,
    ) -> str:
        tz = ZoneInfo(settings.timezone)
        now = datetime.now(tz)

        if not 0 <= minute <= 59:
            raise ValueError("Reminder minute must be between 00 and 59.")

        if meridiem:
            if not 1 <= hour <= 12:
                raise ValueError("12-hour reminder time must use hours 1–12.")
            hour = hour % 12 + (12 if meridiem.lower() == "pm" else 0)
        elif not 0 <= hour <= 23:
            raise ValueError("24-hour reminder time must use hours 00–23.")

        due = now.replace(
            hour=hour, minute=minute, second=0, microsecond=0
        )
        if due <= now:
            due += timedelta(days=1)

        return due.isoformat()

    def _parse_time(self, text: str) -> str | None:
        match = TIME_RE.search(text)
        if not match:
            return None

        try:
            if match.group(1):
                return self._due(
                    int(match.group(1)),
                    int(match.group(2) or 0),
                    match.group(3),
                )
            return self._due(
                int(match.group(4)),
                int(match.group(5)),
                None,
            )
        except ValueError:
            return None

    def process_instruction(
        self,
        conversation_id: str,
        version: int,
        text: str,
    ) -> dict | None:
        lower = text.lower().strip()

        with self.db.transaction() as c:
            current = c.execute(
                """
                SELECT version
                FROM instruction_heads
                WHERE conversation_id=?
                """,
                (conversation_id,),
            ).fetchone()

            if not current or int(current[0]) != version:
                return None

            reminder_match = REMIND_RE.search(text)
            correction = bool(
                re.search(
                    r"\b(actually|instead|change that|make that|move it|change it)\b",
                    lower,
                )
            )

            if reminder_match:
                description = reminder_match.group(1).strip().rstrip(".!? ")
                due_at = self._due(
                    int(reminder_match.group(2)),
                    int(reminder_match.group(3) or 0),
                    reminder_match.group(4),
                )
                logical_key = _logical_key(description)

            elif correction:
                due_at = self._parse_time(text)
                if not due_at:
                    return None

                active = c.execute(
                    """
                    SELECT *
                    FROM actions
                    WHERE conversation_id=? AND status='scheduled'
                    ORDER BY created_at DESC
                    LIMIT 1
                    """,
                    (conversation_id,),
                ).fetchone()

                if active:
                    description = active["description"]
                    logical_key = active["logical_key"]
                else:
                    previous = c.execute(
                        """
                        SELECT content
                        FROM messages
                        WHERE conversation_id=?
                          AND role='user'
                          AND generation_version<?
                        ORDER BY id DESC
                        LIMIT 1
                        """,
                        (conversation_id, version),
                    ).fetchone()

                    prior_match = (
                        REMIND_RE.search(previous["content"])
                        if previous else None
                    )
                    if not prior_match:
                        return None

                    description = (
                        prior_match.group(1).strip().rstrip(".!? ")
                    )
                    logical_key = _logical_key(description)

            else:
                return None

            # Reprocessing the same instruction version must return its
            # existing action rather than incrementing the revision again.
            existing = c.execute(
                """
                SELECT *
                FROM actions
                WHERE conversation_id=?
                  AND logical_key=?
                  AND source_instruction_version=?
                ORDER BY revision DESC
                LIMIT 1
                """,
                (conversation_id, logical_key, version),
            ).fetchone()
            if existing:
                return dict(existing)

            head = c.execute(
                """
                SELECT revision
                FROM action_heads
                WHERE conversation_id=? AND logical_key=?
                """,
                (conversation_id, logical_key),
            ).fetchone()
            revision = int(head[0]) + 1 if head else 1

            c.execute(
                """
                INSERT INTO action_heads(
                    conversation_id, logical_key, revision
                )
                VALUES(?,?,?)
                ON CONFLICT(conversation_id,logical_key)
                DO UPDATE SET revision=excluded.revision
                """,
                (conversation_id, logical_key, revision),
            )

            c.execute(
                """
                UPDATE actions
                SET status='cancelled',
                    updated_at=CURRENT_TIMESTAMP
                WHERE conversation_id=?
                  AND logical_key=?
                  AND status='scheduled'
                """,
                (conversation_id, logical_key),
            )

            idempotency_key = hashlib.sha256(
                f"{conversation_id}:{logical_key}:{revision}".encode()
            ).hexdigest()
            action_id = str(uuid.uuid4())

            c.execute(
                """
                INSERT INTO actions(
                    id, conversation_id, logical_key, revision,
                    description, due_at, status, idempotency_key,
                    source_instruction_version
                )
                VALUES(?,?,?,?,?,?,'scheduled',?,?)
                """,
                (
                    action_id,
                    conversation_id,
                    logical_key,
                    revision,
                    description,
                    due_at,
                    idempotency_key,
                    version,
                ),
            )

            row = c.execute(
                "SELECT * FROM actions WHERE id=?",
                (action_id,),
            ).fetchone()
            return dict(row)

    def tick(self) -> list[dict]:
        now = datetime.now(
            ZoneInfo(settings.timezone)
        ).isoformat()
        fired = []

        with self.db.transaction() as c:
            rows = c.execute(
                """
                SELECT a.*
                FROM actions a
                JOIN action_heads h
                  ON h.conversation_id=a.conversation_id
                 AND h.logical_key=a.logical_key
                 AND h.revision=a.revision
                WHERE a.status='scheduled'
                  AND a.due_at<=?
                """,
                (now,),
            ).fetchall()

            for row in rows:
                cur = c.execute(
                    """
                    UPDATE actions
                    SET status='triggered',
                        updated_at=CURRENT_TIMESTAMP
                    WHERE id=?
                      AND status='scheduled'
                      AND revision=?
                    """,
                    (row["id"], row["revision"]),
                )
                if cur.rowcount:
                    fired.append(dict(row) | {"status": "triggered"})

        return fired

    def cancel(self, action_id: str) -> bool:
        with self.db.transaction() as c:
            cur = c.execute(
                """
                UPDATE actions
                SET status='cancelled',
                    updated_at=CURRENT_TIMESTAMP
                WHERE id=? AND status='scheduled'
                """,
                (action_id,),
            )
            return cur.rowcount > 0
