
import asyncio
import json
from typing import AsyncIterator

import httpx

from .config import settings


SYSTEM_PROMPT = """You are YUNO, a helpful real-time AI assistant.
Be clear, warm and technically accurate.
Use retrieved memory only when relevant; if memories conflict,
prefer the newest explicitly corrected fact.
Never claim an external reminder notification was sent:
reminders are stored and surfaced inside this prototype.
The system handles reminder scheduling separately from your text response.
"""


class ModelRouter:

    def __init__(self):
        # Tracks the provider used by the latest completed/active route.
        # Used for testability and observability.
        self.last_route = None

    def choose(self, prompt: str, privacy: bool = False) -> str:
        p = prompt.lower()

        complex_markers = [
            "analyze", "analysis", "architecture", "architect",
            "compare", "debug", "implement", "implementation",
            "explain why", "step by step", "write code",
            "design a system", "design an ai", "design a scalable",
            "scalable", "enterprise", "agent", "ai agent",
            "rag", "mcp", "llm", "machine learning",
            "evaluate", "technical", "system design",
            "build an application", "develop an application",
        ]

        if privacy or any(
            x in p for x in [
                "keep this local",
                "private",
                "do not send to cloud",
                "don't send to cloud",
            ]
        ):
            return "local"

        if len(prompt) > 650 or any(
            x in p for x in complex_markers
        ):
            return "cloud" if settings.gemini_api_key else "local"

        return "local"

    async def _ollama(
        self, messages: list[dict]
    ) -> AsyncIterator[str]:

        payload = {
            "model": settings.ollama_chat_model,
            "messages": messages,
            "stream": True,
            "options": {"temperature": 0.55},
        }

        timeout = httpx.Timeout(
            connect=4.0,
            read=120.0,
            write=30.0,
            pool=10.0,
        )

        async with httpx.AsyncClient(timeout=timeout) as client:
            async with client.stream(
                "POST",
                f"{settings.ollama_base_url}/api/chat",
                json=payload,
            ) as response:

                response.raise_for_status()

                async for line in response.aiter_lines():

                    if not line:
                        continue

                    data = json.loads(line)

                    chunk = data.get(
                        "message", {}
                    ).get("content", "")

                    if chunk:
                        yield chunk

                    if data.get("done"):
                        break

    async def _gemini(
        self, messages: list[dict]
    ) -> AsyncIterator[str]:

        contents = []

        for message in messages:

            if message["role"] == "system":
                continue

            contents.append({
                "role": (
                    "model"
                    if message["role"] == "assistant"
                    else "user"
                ),
                "parts": [{"text": message["content"]}],
            })

        url = (
            "https://generativelanguage.googleapis.com/"
            f"v1beta/models/{settings.gemini_model}:"
            "streamGenerateContent?alt=sse"
            f"&key={settings.gemini_api_key}"
        )

        payload = {
            "system_instruction": {
                "parts": [{"text": SYSTEM_PROMPT}]
            },
            "contents": contents,
            "generationConfig": {"temperature": 0.55},
        }

        timeout = httpx.Timeout(
            connect=10.0,
            read=180.0,
            write=30.0,
            pool=10.0,
        )

        received_text = False

        async with httpx.AsyncClient(timeout=timeout) as client:
            async with client.stream(
                "POST",
                url,
                json=payload,
            ) as response:

                response.raise_for_status()

                async for line in response.aiter_lines():

                    if not line.startswith("data:"):
                        continue

                    raw = line[5:].strip()

                    if raw == "[DONE]":
                        break

                    try:
                        data = json.loads(raw)

                        parts = (
                            data.get("candidates", [{}])[0]
                            .get("content", {})
                            .get("parts", [])
                        )

                        for part in parts:
                            chunk = part.get("text", "")

                            if chunk:
                                received_text = True
                                yield chunk

                    except (
                        json.JSONDecodeError,
                        IndexError,
                        KeyError,
                    ):
                        continue

        if not received_text:
            raise RuntimeError(
                "Gemini completed without returning response text."
            )

    @staticmethod
    def _is_retryable(exc: Exception) -> bool:

        if isinstance(
            exc,
            (
                httpx.TimeoutException,
                httpx.NetworkError,
                httpx.RemoteProtocolError,
            ),
        ):
            return True

        if isinstance(exc, httpx.HTTPStatusError):
            return exc.response.status_code in (
                429, 500, 502, 503, 504
            )

        return False

    async def stream(
        self,
        messages: list[dict],
        prompt: str,
        privacy: bool = False,
    ) -> AsyncIterator[tuple[str, str]]:

        # Reset route information for this generation.
        self.last_route = None

        preferred = self.choose(prompt, privacy)

        providers = [
            preferred,
            "local" if preferred == "cloud" else "cloud",
        ]

        errors = []

        for provider in providers:

            if provider == "cloud" and not settings.gemini_api_key:
                errors.append(
                    "Gemini API key is not configured"
                )
                continue

            max_attempts = 2 if provider == "cloud" else 1

            for attempt in range(max_attempts):

                emitted = False

                try:

                    source = (
                        self._gemini(messages)
                        if provider == "cloud"
                        else self._ollama(messages)
                    )

                    async for chunk in source:

                        emitted = True

                        # Record the provider actually producing output.
                        self.last_route = provider

                        yield chunk, provider

                    return

                except Exception as exc:

                    print(
                        f"[ModelRouter] {provider.upper()} "
                        f"FAILED (attempt {attempt + 1}): {exc!r}",
                        flush=True,
                    )

                    errors.append(
                        f"{provider}: {str(exc)[:180]}"
                    )

                    # Never retry or switch after partial output.
                    if emitted:
                        raise RuntimeError(
                            "Provider connection failed after "
                            "streaming began: " + errors[-1]
                        )

                    # Retry only temporary Gemini/network failures.
                    if (
                        provider == "cloud"
                        and attempt == 0
                        and self._is_retryable(exc)
                    ):
                        await asyncio.sleep(1.5)
                        continue

                    break

        raise RuntimeError(
            "No AI provider is available. "
            + " | ".join(errors)
            + ". Start Ollama or configure GEMINI_API_KEY."
        )
