
import asyncio
import json
import re
import uuid

from contextlib import asynccontextmanager

from fastapi import (
    FastAPI,
    WebSocket,
    WebSocketDisconnect,
    HTTPException,
)

from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from .config import settings
from .db import Database
from .memory import MemoryService
from .actions import ActionService
from .llm import ModelRouter, SYSTEM_PROMPT


# --------------------------------------------------
# SERVICES
# --------------------------------------------------

DB = Database()
MEMORY = MemoryService(DB)
ACTIONS = ActionService(DB)
ROUTER = ModelRouter()


# --------------------------------------------------
# REQUEST MODELS
# --------------------------------------------------

class MemoryInput(BaseModel):
    key: str = Field(min_length=1, max_length=100)
    value: str = Field(min_length=1, max_length=1000)
    category: str = "profile"


class ChatInput(BaseModel):
    content: str = Field(min_length=1, max_length=12000)
    conversation_id: str = "default"
    user_id: str | None = None


# --------------------------------------------------
# WEBSOCKET CONNECTION MANAGER
# --------------------------------------------------

class ConnectionManager:
    """
    Coordinates generation tasks and serializes outbound events against
    instruction-version changes.

    gate_locks protect the check-version + send operation and the database
    instruction-version increment. message_locks serialize new-message
    orchestration for the same conversation.
    """

    def __init__(self):
        self.active: dict[str, asyncio.Task] = {}
        self.active_request_ids: dict[str, str] = {}
        self.gate_locks: dict[str, asyncio.Lock] = {}
        self.message_locks: dict[str, asyncio.Lock] = {}
        self.send_locks: dict[int, asyncio.Lock] = {}

    def gate_lock(self, cid: str) -> asyncio.Lock:
        return self.gate_locks.setdefault(cid, asyncio.Lock())

    def message_lock(self, cid: str) -> asyncio.Lock:
        return self.message_locks.setdefault(cid, asyncio.Lock())

    async def send(self, ws: WebSocket, payload: dict):
        lock = self.send_locks.setdefault(id(ws), asyncio.Lock())
        async with lock:
            await ws.send_json(payload)

    async def send_if_current(
        self,
        ws: WebSocket,
        cid: str,
        version: int,
        payload: dict,
    ) -> bool:
        """
        Atomically serialize the current-version check with sending.
        Once a newer instruction version is committed, an older generation
        cannot send another token, completion, memory, or action event.
        """
        async with self.gate_lock(cid):
            if DB.current_version(cid) != version:
                return False

            await self.send(ws, payload)
            return True

    async def cancel_and_wait(
        self,
        cid: str,
        request_id: str | None = None,
    ):
        task = self.active.get(cid)

        if task is None or task is asyncio.current_task():
            return

        active_id = self.active_request_ids.get(cid)
        if request_id and active_id and request_id != active_id:
            return

        if not task.done():
            task.cancel()

        try:
            await task
        except asyncio.CancelledError:
            pass
        except Exception as exc:
            print("Previous generation stopped with error:", exc)

        if self.active.get(cid) is task:
            self.active.pop(cid, None)
            self.active_request_ids.pop(cid, None)

    def register(
        self,
        cid: str,
        task: asyncio.Task,
        request_id: str,
    ):
        self.active[cid] = task
        self.active_request_ids[cid] = request_id

        def cleanup(completed_task):
            if self.active.get(cid) is completed_task:
                self.active.pop(cid, None)
                self.active_request_ids.pop(cid, None)

        task.add_done_callback(cleanup)


MANAGER = ConnectionManager()


def invalidate_instruction_version(conversation_id: str) -> int:
    """Advance the conversation version without inserting a fake user message."""
    with DB.transaction() as c:
        c.execute(
            "UPDATE instruction_heads SET version = version + 1 WHERE conversation_id = ?",
            (conversation_id,),
        )
        row = c.execute(
            "SELECT version FROM instruction_heads WHERE conversation_id = ?",
            (conversation_id,),
        ).fetchone()
        if not row:
            raise RuntimeError(
                f"Instruction head missing for conversation {conversation_id}"
            )
        return int(row[0])


# --------------------------------------------------
# REMINDER SCHEDULER
# --------------------------------------------------

async def scheduler_loop():

    while True:

        try:
            fired = await asyncio.to_thread(ACTIONS.tick)

            # Triggered reminders are durable and surfaced
            # through the actions API.

        except asyncio.CancelledError:
            raise

        except Exception as exc:
            print("scheduler error:", exc)

        await asyncio.sleep(1)


# --------------------------------------------------
# APPLICATION LIFECYCLE
# --------------------------------------------------

@asynccontextmanager
async def lifespan(app: FastAPI):

    task = asyncio.create_task(scheduler_loop())

    yield

    task.cancel()

    try:
        await task

    except asyncio.CancelledError:
        pass


# --------------------------------------------------
# FASTAPI APPLICATION
# --------------------------------------------------

app = FastAPI(
    title="YUNO AI API",
    version="1.0.0",
    description=(
        "Real-time conversational AI, safe actions, "
        "memory and hybrid inference."
    ),
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=list(settings.cors_origins),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# --------------------------------------------------
# HEALTH CHECK
# --------------------------------------------------

@app.get("/api/health")
async def health():

    local_ok = False

    try:
        import httpx

        async with httpx.AsyncClient(
            timeout=1.5
        ) as client:

            response = await client.get(
                f"{settings.ollama_base_url}/api/tags"
            )

            local_ok = response.status_code == 200

    except Exception:
        pass

    return {
        "status": "ok",
        "local_model_available": local_ok,
        "local_model": settings.ollama_chat_model,
        "cloud_configured": bool(settings.gemini_api_key),
        "cloud_model": settings.gemini_model,
        "database": "sqlite",
    }


# --------------------------------------------------
# CONVERSATION ENDPOINTS
# --------------------------------------------------

@app.get("/api/conversations/{conversation_id}/messages")
async def get_messages(conversation_id: str):

    return {
        "messages": DB.messages(conversation_id)
    }


# --------------------------------------------------
# ACTION / REMINDER ENDPOINTS
# --------------------------------------------------

@app.get("/api/actions")
async def get_actions(conversation_id: str | None = None):

    return {
        "actions": DB.actions(conversation_id)
    }


@app.post("/api/actions/{action_id}/cancel")
async def cancel_action(action_id: str):

    if not ACTIONS.cancel(action_id):
        raise HTTPException(
            404,
            "Scheduled action not found or already triggered",
        )

    return {"ok": True}


# --------------------------------------------------
# MEMORY ENDPOINTS
# --------------------------------------------------

@app.get("/api/memories")
async def get_memories(
    user_id: str = settings.default_user_id,
):

    return {
        "memories": DB.memories(user_id)
    }


@app.post("/api/memories")
async def create_memory(
    body: MemoryInput,
    user_id: str = settings.default_user_id,
):

    memory = await MEMORY.upsert(
        user_id,
        body.key.strip().lower(),
        body.value.strip(),
        body.category,
    )

    return {"memory": memory}


@app.delete("/api/memories/{memory_id}")
async def delete_memory(
    memory_id: int,
    user_id: str = settings.default_user_id,
):

    if not MEMORY.delete(user_id, memory_id):
        raise HTTPException(
            404,
            "Memory not found",
        )

    return {"ok": True}


# --------------------------------------------------
# MODEL ROUTER INFORMATION
# --------------------------------------------------

@app.get("/api/router")
async def router_info():

    return {
        "local_model": settings.ollama_chat_model,
        "cloud_model": settings.gemini_model,
        "cloud_configured": bool(settings.gemini_api_key),
        "routing": (
            "privacy/simple -> local; "
            "complex -> cloud when configured; "
            "provider fallback before first token"
        ),
    }


# --------------------------------------------------
# AI GENERATION
# --------------------------------------------------

async def run_generation(
    ws: WebSocket,
    cid: str,
    user_id: str,
    version: int,
    content: str,
    request_id: str,
):
    try:
        if DB.current_version(cid) != version:
            return

        captured = await MEMORY.capture_explicit(
            user_id, content, cid, version
        )
        if DB.current_version(cid) != version:
            return

        action = await asyncio.to_thread(
            ACTIONS.process_instruction, cid, version, content
        )
        if DB.current_version(cid) != version:
            # A worker thread cannot be force-stopped by task.cancel().
            # If it committed a reminder just before cancellation won the
            # race, immediately cancel that stale scheduled action.
            if action and action.get("id"):
                await asyncio.to_thread(ACTIONS.cancel, action["id"])
            return

        memories = await MEMORY.retrieve(user_id, content)
        if DB.current_version(cid) != version:
            return

        history = DB.generation_history(cid, current_version=version, limit=24)
        if DB.current_version(cid) != version:
            return

        context = "\n".join(
            f"- {m['memory_key']}: {m['value']}" for m in memories
        )
        system = SYSTEM_PROMPT + (
            "\nRelevant persistent memory:\n" + context if context else ""
        )
        messages = (
            [{"role": "system", "content": system}]
            + [
                {"role": m["role"], "content": m["content"]}
                for m in history
                if m["role"] in ("user", "assistant")
            ]
        )

        assembled = ""
        actual_provider = ROUTER.choose(content)

        # Announce the active request before side-channel events.
        sent = await MANAGER.send_if_current(
            ws, cid, version,
            {
                "type": "generation_start",
                "version": version,
                "request_id": request_id,
                "route": actual_provider,
            },
        )
        if not sent:
            return

        if action:
            sent = await MANAGER.send_if_current(
                ws, cid, version,
                {
                    "type": "action_update",
                    "version": version,
                    "request_id": request_id,
                    "action": action,
                },
            )
            if not sent:
                return

        if captured:
            sent = await MANAGER.send_if_current(
                ws, cid, version,
                {
                    "type": "memory_update",
                    "version": version,
                    "request_id": request_id,
                    "memory": captured,
                },
            )
            if not sent:
                return

        async for chunk, used_provider in ROUTER.stream(messages, content):
            actual_provider = used_provider
            assembled += chunk

            sent = await MANAGER.send_if_current(
                ws, cid, version,
                {
                    "type": "token",
                    "version": version,
                    "request_id": request_id,
                    "text": chunk,
                    "route": used_provider,
                },
            )
            if not sent:
                return

        saved = await asyncio.to_thread(
            DB.save_assistant_if_current,
            cid,
            version,
            assembled,
            actual_provider,
        )

        if not saved:
            await MANAGER.send_if_current(
                ws, cid, version,
                {
                    "type": "generation_cancelled",
                    "version": version,
                    "request_id": request_id,
                    "reason": "superseded_before_commit",
                },
            )
            return

        await MANAGER.send_if_current(
            ws, cid, version,
            {
                "type": "generation_complete",
                "version": version,
                "request_id": request_id,
                "route": actual_provider,
                "text": assembled,
            },
        )

    except asyncio.CancelledError:
        try:
            await MANAGER.send_if_current(
                ws, cid, version,
                {
                    "type": "generation_cancelled",
                    "version": version,
                    "request_id": request_id,
                    "reason": "interrupted",
                },
            )
        except Exception:
            pass
        raise

    except Exception as exc:
        try:
            await MANAGER.send_if_current(
                ws, cid, version,
                {
                    "type": "generation_error",
                    "version": version,
                    "request_id": request_id,
                    "message": str(exc),
                },
            )
        except Exception:
            pass


# --------------------------------------------------
# WEBSOCKET CHAT
# --------------------------------------------------

@app.websocket("/ws/{conversation_id}")
async def websocket_chat(
    ws: WebSocket,
    conversation_id: str,
):

    await ws.accept()

    user_id = settings.default_user_id

    DB.ensure_conversation(
        conversation_id,
        user_id,
    )

    try:

        while True:

            packet = await ws.receive_json()
            kind = packet.get("type")

            # Explicit cancellation.
            if kind == "cancel":
                request_id = str(packet.get("request_id") or "")
                active_id = MANAGER.active_request_ids.get(conversation_id)

                # Ignore a delayed cancel belonging to an older request.
                if not request_id or not active_id or request_id == active_id:
                    async with MANAGER.gate_lock(conversation_id):
                        await asyncio.to_thread(
                            invalidate_instruction_version,
                            conversation_id,
                        )

                    await MANAGER.cancel_and_wait(
                        conversation_id,
                        request_id or None,
                    )

                await MANAGER.send(
                    ws,
                    {
                        "type": "cancel_ack",
                        "request_id": request_id,
                    },
                )
                continue

            if kind != "user_message":
                continue

            content = str(
                packet.get("content", "")
            ).strip()

            if not content:
                continue

            request_id = str(packet.get("request_id") or uuid.uuid4())

            # Invalidate older work FIRST, before waiting for cancellation.
            async with MANAGER.message_lock(conversation_id):
                async with MANAGER.gate_lock(conversation_id):
                    version = await asyncio.to_thread(
                        DB.begin_instruction,
                        conversation_id,
                        user_id,
                        content,
                    )

                # Older tasks now fail their version checks.
                await MANAGER.cancel_and_wait(conversation_id)

                # Another connection may have submitted a newer instruction.
                if DB.current_version(conversation_id) != version:
                    continue

                task = asyncio.create_task(
                    run_generation(
                        ws,
                        conversation_id,
                        user_id,
                        version,
                        content,
                        request_id,
                    )
                )
                MANAGER.register(conversation_id, task, request_id)

    except WebSocketDisconnect:

        await MANAGER.cancel_and_wait(
            conversation_id
        )

    except asyncio.CancelledError:

        await MANAGER.cancel_and_wait(
            conversation_id
        )

        raise

    except Exception as exc:

        print("websocket closed:", exc)

        await MANAGER.cancel_and_wait(
            conversation_id
        )
