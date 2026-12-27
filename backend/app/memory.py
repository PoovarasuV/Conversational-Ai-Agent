
import json
import math
import re

import httpx

from .db import Database
from .config import settings


def _tokens(s: str) -> set[str]:
    raw = re.findall(r"[a-zA-Z0-9']+", s.lower())

    return {
        ("prefer" if x == "preference" or x.startswith("prefer") else x)
        for x in raw
        if len(x) > 1
    }


def _clean_value(value: str) -> str:
    """Remove unnecessary whitespace, quotes and trailing punctuation."""
    value = re.sub(r"\s+", " ", value).strip()
    value = value.strip("\"'` ")
    return value.rstrip(" .!?,;:")


def cosine(a: list[float], b: list[float]) -> float:

    if not a or not b or len(a) != len(b):
        return 0.0

    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))

    return dot / (na * nb) if na and nb else 0.0


class MemoryService:

    def __init__(self, db: Database):
        self.db = db

    async def embed(self, text: str) -> list[float] | None:

        try:
            async with httpx.AsyncClient(timeout=5) as client:

                r = await client.post(
                    f"{settings.ollama_base_url}/api/embed",
                    json={
                        "model": settings.ollama_embed_model,
                        "input": text
                    }
                )

                if r.status_code == 200:
                    data = r.json().get("embeddings", [])

                    if data:
                        return data[0]

                r = await client.post(
                    f"{settings.ollama_base_url}/api/embeddings",
                    json={
                        "model": settings.ollama_embed_model,
                        "prompt": text
                    }
                )

                if r.status_code == 200:
                    return r.json().get("embedding")

        except Exception:
            pass

        return None

    async def upsert(
        self,
        user_id: str,
        key: str,
        value: str,
        category: str = "profile",
        conversation_id: str | None = None,
        instruction_version: int | None = None
    ) -> dict | None:

        value = _clean_value(value)

        if not key or not value:
            return None

        embedding = await self.embed(f"{key}: {value}")

        with self.db.transaction() as c:

            if conversation_id is not None and instruction_version is not None:

                head = c.execute(
                    "SELECT version FROM instruction_heads WHERE conversation_id=?",
                    (conversation_id,)
                ).fetchone()

                if not head or int(head[0]) != instruction_version:
                    return None

            c.execute(
                """
                INSERT INTO memories(
                    user_id,
                    memory_key,
                    value,
                    category,
                    embedding,
                    updated_at
                )
                VALUES(?,?,?,?,?,CURRENT_TIMESTAMP)

                ON CONFLICT(user_id,memory_key)
                DO UPDATE SET
                    value=excluded.value,
                    category=excluded.category,
                    embedding=excluded.embedding,
                    updated_at=CURRENT_TIMESTAMP
                """,
                (
                    user_id,
                    key,
                    value,
                    category,
                    json.dumps(embedding) if embedding else None
                )
            )

            row = c.execute(
                """
                SELECT id, user_id, memory_key, value, category, updated_at
                FROM memories
                WHERE user_id=? AND memory_key=?
                """,
                (user_id, key)
            ).fetchone()

            return dict(row)

    async def capture_explicit(
        self,
        user_id: str,
        message: str,
        conversation_id: str | None = None,
        instruction_version: int | None = None
    ) -> dict | None:

        text = re.sub(r"\s+", " ", message.strip())

        if not text:
            return None

        # 1. Explicit facts:
        # Remember that my project is called YUNO.
        # Remember that my college is VIT.
        #
        # The optional "called" is excluded from the stored value.

        fact_pattern = (
            r"^(?:please\s+)?remember that\s+"
            r"(.+?)\s+(?:is|are)\s+(?:called\s+)?"
            r"(.+?)[.!?]?$"
        )

        m = re.match(fact_pattern, text, re.I)

        if m:
            key = _clean_value(m.group(1))
            value = _clean_value(m.group(2))

            key = re.sub(r"\s+", "_", key.lower())[:80]

            if key and value:
                return await self.upsert(
                    user_id,
                    key,
                    value,
                    "fact",
                    conversation_id,
                    instruction_version
                )

        # 2. Name:
        # My name is Poovarasu.

        name_pattern = (
            r"^(?:my name is)\s+"
            r"(.+?)[.!?]?$"
        )

        m = re.match(name_pattern, text, re.I)

        if m:
            value = _clean_value(m.group(1))

            if value:
                return await self.upsert(
                    user_id,
                    "name",
                    value,
                    "profile",
                    conversation_id,
                    instruction_version
                )

        # 3. Preferences:
        # I prefer Python.
        # Actually, I prefer Java.
        #
        # Capture only the preference statement.
        # A following question or explanation is not stored.

        preference_pattern = (
            r"^(?:actually,?\s*)?"
            r"(?:i prefer|i like|i use)\s+"
            r"([^.!?]+)"
            r"(?:[.!?].*)?$"
        )

        m = re.match(preference_pattern, text, re.I)

        if m:
            value = _clean_value(m.group(1))

            if value:
                return await self.upsert(
                    user_id,
                    "preference",
                    value,
                    "preference",
                    conversation_id,
                    instruction_version
                )

        return None

    async def retrieve(
        self,
        user_id: str,
        query: str,
        limit: int = 5
    ) -> list[dict]:

        # Explicitly close the SQLite read connection.
        with self.db.connection() as c:
            rows = c.execute(
                """
                SELECT id, memory_key, value, category, embedding, updated_at
                FROM memories
                WHERE user_id=?
                """,
                (user_id,)
            ).fetchall()

        if not rows:
            return []

        qvec = await self.embed(query)

        scored = []
        qt = _tokens(query)

        for row in rows:

            item = dict(row)
            score = 0.0

            if qvec and item.get("embedding"):

                try:
                    score = cosine(
                        qvec,
                        json.loads(item["embedding"])
                    )

                except Exception:
                    score = 0.0

            overlap = (
                len(qt & _tokens(item["memory_key"] + " " + item["value"]))
                / max(1, len(qt))
            )

            score = max(score, overlap)

            if score > 0.04:
                scored.append((score, item))

        scored.sort(
            key=lambda x: x[0],
            reverse=True
        )

        return [
            {
                **{k: v for k, v in item.items() if k != "embedding"},
                "relevance": round(score, 3)
            }
            for score, item in scored[:limit]
        ]

    def delete(self, user_id: str, memory_id: int) -> bool:

        with self.db.transaction() as c:

            cur = c.execute(
                "DELETE FROM memories WHERE id=? AND user_id=?",
                (memory_id, user_id)
            )

            return cur.rowcount > 0
