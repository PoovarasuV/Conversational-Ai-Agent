# YUNO AI — Architecture

## Component architecture

```mermaid
flowchart TD
    U[User: text or voice] --> FE[Next.js + TypeScript UI]
    FE <-->|WebSocket: tokens, cancellation, events| API[FastAPI WebSocket Gateway]
    FE -->|REST: actions, memories, health| API
    API --> CM[Conversation + Version Manager]
    CM --> DB[(SQLite: messages, heads, actions, memories)]
    CM --> MS[Memory Service]
    MS --> EMB[Ollama Embeddings / lexical fallback]
    MS --> DB
    CM --> AS[Action Service]
    AS --> DB
    CM --> RT[Hybrid Model Router]
    RT -->|Simple / private| OL[Ollama Qwen 3 8B]
    RT -->|Complex when configured| GM[Gemini API]
    RT -->|Fallback before first token| OL
    RT -->|Fallback before first token| GM
    SCH[Async reminder scheduler] --> AS
    AS --> DB
```

## Instruction and action lifecycle

```mermaid
sequenceDiagram
    participant User
    participant UI
    participant WS as FastAPI WebSocket
    participant DB as SQLite
    participant LLM as Model Router
    participant Action as Action Service

    User->>UI: Remind me to call Rahul at 6 PM
    UI->>WS: user_message
    WS->>DB: BEGIN IMMEDIATE; increment conversation version to 1; save message
    WS->>Action: process instruction version 1
    Action->>DB: create action revision 1 (scheduled)
    WS->>LLM: stream response for version 1
    User->>UI: Actually, make that 7 PM
    UI->>WS: newer user_message
    WS->>WS: cancel prior generation task
    WS->>DB: BEGIN IMMEDIATE; increment version to 2; save message
    WS->>Action: process correction version 2
    Action->>DB: cancel revision 1; atomically create revision 2
    WS->>LLM: stream response for version 2
    LLM-->>UI: version 2 tokens
    WS->>DB: commit assistant response only if version still 2
```

## Memory lifecycle

```mermaid
flowchart LR
    M[New user message] --> E{Explicit durable fact?}
    E -->|Yes| UPSERT[Upsert memory by user + key]
    E -->|No| TEMP[Keep only in conversation history]
    UPSERT --> V[Create embedding with Ollama when available]
    V --> SQL[(SQLite memory table)]
    Q[Next user query] --> RET[Retrieve relevant memories]
    SQL --> RET
    RET --> CTX[Add relevant facts to system context]
    CTX --> AI[LLM response]
```
