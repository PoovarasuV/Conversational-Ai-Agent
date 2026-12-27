# Technical Design and Engineering Decisions

## 1. Real-time conversation

The browser connects to `/ws/{conversation_id}`. Each user message is stored before generation and receives a monotonically increasing conversation instruction version. The server streams provider chunks as WebSocket events. The frontend also tracks the active version and only appends chunks for that version. A stop action cancels the active asyncio task. Sending a newer message automatically cancels the previous generation task.

Assistant output is committed only through `save_assistant_if_current`, which opens a SQLite `BEGIN IMMEDIATE` transaction and compares the generation version to the current conversation version. This is the final guard against a late response being saved after a newer instruction.

Voice input uses the browser SpeechRecognition/WebkitSpeechRecognition API. Voice output uses SpeechSynthesisUtterance. Voice processing is local to the browser; no audio recording is uploaded by this prototype.

## 2. Interruption and action safety

The design uses two separate version scopes:

- **Conversation instruction version:** increments for every incoming message. It controls generation cancellation and stale assistant-response commits.
- **Action revision:** increments per `(conversation_id, logical_key)`. It controls the current revision of a reminder. Unrelated conversation messages do not invalidate an existing reminder.

For a new reminder, the Action Service starts a write transaction, verifies that the instruction version is still current, increments the action revision, cancels any prior scheduled revision with the same logical key, and inserts a new scheduled row. A correction such as “Actually, make that 7 PM” targets the latest scheduled reminder in the conversation and creates a new revision with the corrected due time.

`BEGIN IMMEDIATE` serializes competing SQLite writers. The transaction verifies current version before mutation. The action head has a composite primary key, and every action has a unique idempotency key derived from conversation, logical key and revision. A stale worker cannot write an action after a newer instruction has advanced the conversation version. The scheduler joins actions to the action-head table and transitions only the current scheduled revision. Its `UPDATE ... WHERE status='scheduled' AND revision=?` is conditional, so repeated scheduler polls cannot trigger the same action twice.

Cancellation of an asyncio task is an optimization, not the correctness boundary. Correctness comes from version checks and atomic conditional database writes. In a multi-process deployment, the SQLite database remains the shared source of truth for these checks, though a production high-throughput deployment should move the same transaction pattern to PostgreSQL and use a distributed job queue.

## 3. Context and memory

Short-term memory is the ordered message history for a conversation. Persistent memory is stored separately in the `memories` table with a stable key and value. Explicit statements such as `My name is Rahul`, `I prefer Python`, and `Remember that ...` are candidates for persistent storage. An update to the same key overwrites the previous value rather than creating an unresolved duplicate. A temporary instruction is not persisted.

When available, the memory service asks Ollama for an embedding using the configured embedding model. It stores the vector as JSON and ranks memory using cosine similarity. If the embedding endpoint/model is unavailable, it falls back to token-overlap scoring. Retrieval is scoped to the configured user ID and relevant memories are inserted into the system context.

## 4. Hybrid local/cloud inference

The routing policy prefers local Ollama for simple requests and requests that explicitly ask to remain local/private. Longer or reasoning-heavy prompts prefer Gemini if an API key is configured. If the preferred provider cannot connect before emitting a token, the router tries the other configured provider. It does not switch providers after streaming has begun because that could duplicate or corrupt partial output.

Trade-offs:

- **Latency:** local avoids internet round trips but depends on device speed; cloud can be faster for large reasoning workloads.
- **Cost:** local uses hardware/electricity; Gemini is API-billed.
- **Reliability:** local depends on Ollama availability; cloud depends on internet and provider availability. Pre-token fallback improves resilience.
- **Privacy:** local requests stay on-device. Cloud-routed prompts are sent to Gemini; users should avoid entering sensitive data unless they accept that processing.

## 5. Reliability and failure handling

- New instruction: cancels previous task and advances version.
- Stale stream chunk: backend checks current version before forwarding; frontend filters by version.
- Stale final response: atomic version check rejects the database commit.
- Duplicate reminder: unique idempotency key and conditional state transition prevent double trigger.
- Network/provider error: error is surfaced to the client. Fallback is only attempted before first token; no unsafe replay of partial output.
- Memory conflict: stable memory key is upserted, so the corrected preference replaces the previous value.

## 6. Deliberate prototype boundary

The reminder engine fully persists, revises, cancels and triggers in-app reminders. It does not integrate with an external notification provider (SMS, email, push or calendar). The UI explicitly describes this boundary to avoid claiming a notification was delivered when it was not. The assignment's action-safety and race-condition mechanism is implemented within the prototype.
