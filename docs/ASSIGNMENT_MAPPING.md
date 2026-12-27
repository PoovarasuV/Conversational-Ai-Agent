# Assignment Requirement Mapping

| Assignment task | Implemented files / surfaces | Evidence |
|---|---|---|
| Task 1 — real-time conversational AI | `frontend/app/page.tsx`, `backend/app/main.py`, `backend/app/llm.py` | WebSocket streaming, conversation history, stop and supersede controls, browser voice APIs |
| Task 2 — interruption and action management | `backend/app/actions.py`, `backend/app/db.py`, `backend/app/main.py` | Conversation versions, action revisions, atomic transactions, idempotency keys, cancellation and stale commit checks |
| Task 3 — context and memory | `backend/app/memory.py`, SQLite `memories` table, Memory Vault UI | Short-term message history, persistent facts, embeddings/lexical fallback, correction upsert and retrieval |
| Task 4 — local/cloud architecture | `backend/app/llm.py`, `backend/app/config.py`, AI Routing UI | Complexity/privacy routing, Ollama Qwen 3 8B, Gemini API, pre-token fallback |
| Task 5 — reliability and evaluation | `backend/tests/test_core.py`, `docs/TESTING_REPORT.md` | Ten automated tests for concurrency, stale actions, network failures, duplicate trigger, memory conflict and routing |

## Deliverables

- Working prototype: Next.js frontend + FastAPI backend.
- Source code: included in the repository folder.
- Architecture diagram: `ARCHITECTURE.md` (Mermaid diagrams).
- Technical documentation: `TECHNICAL_DESIGN.md`.
- Testing report: `TESTING_REPORT.md`.
- Demo video: intentionally not included; record it on the user's machine.
