# YUNO AI — Real-Time Conversational AI & Intelligent Action Management

YUNO is a full-stack conversational AI prototype built for the **YUNO Technical Assignment — Round 2**. It combines real-time chat, interruption-aware instruction handling, persistent memory, intelligent action management, and hybrid local/cloud model routing.

The prototype demonstrates the five assignment areas:

1. Real-time conversational AI
2. Intelligent action and interruption management
3. Context and memory management
4. Local vs. cloud AI architecture
5. System reliability and evaluation

> **Project status:** Working prototype. This README distinguishes observed behaviour from features that still require further validation.

---

## Screenshots

Create a `screenshots/` folder in the project root. Save your screenshots using these exact filenames. Once the images are in that folder and committed to GitHub, they will appear below.

| Filename | Screenshot to capture |
|---|---|
| `01-dashboard.png` | Full YUNO dashboard showing chat and the System Pulse sidebar |
| `02-streaming-chat.png` | A normal question while the assistant is streaming its response
| `03-interruption-handling.png` | Send a newer instruction while an older response is generating; show the newest response |
| `04-action-center.png` | Action Center showing a reminder and its scheduled status |
| `05-action-revision-history.png` | Reminder history showing an older revision cancelled and the latest revision scheduled |
| `06-memory-vault.png` | Memory interface showing a saved user fact or preference |
| `07-memory-correction.png` | The Java-to-Python memory correction scenario and YUNO's latest answer |
| `08-ai-routing.png` | AI Routing or System Pulse showing local Qwen and cloud Gemini availability |
| `09-offline-fallback.png` | Successful local-model response after cloud connectivity is unavailable |
| `10-test-results.png` | Terminal showing the result of `pytest -q` |

### Application screenshots

![YUNO dashboard](screenshots/01-dashboard.png)

![Streaming chat](screenshots/02-streaming-chat.png)

![Interruption handling](screenshots/03-interruption-handling.png)

![Action Center](screenshots/04-action-center.png)

![Action revision history](screenshots/05-action-revision-history.png)

![Memory Vault](screenshots/06-memory-vault.png)

![Memory correction](screenshots/07-memory-correction.png)

![AI routing](screenshots/08-ai-routing.png)

![Offline fallback](screenshots/09-offline-fallback.png)

![Automated test results](screenshots/10-test-results.png)

---

## Features

- Streaming chat over WebSockets with conversation history.
- Stop generation and automatic cancellation when a newer user instruction arrives.
- Text input plus browser-native speech recognition and speech synthesis.
- Reminder parsing, correction (for example, 6 PM → 7 PM), action revisioning, cancellation and in-app due-state handling.
- SQLite transactions, per-action revision heads and unique idempotency keys.
- Persistent user memory with Ollama embeddings when available and deterministic token-overlap retrieval as a fallback.
- Hybrid routing: privacy-sensitive/simple requests prefer local Ollama; complex requests prefer Gemini when configured.
- Provider fallback is attempted only before the first streamed token, avoiding mixed responses from two providers.
- Dashboard for chat, actions, memories and routing health.
- Pytest coverage for stale instructions, reminder revision, duplicate firing, stale response commits and memory correction.

---

## Architecture

```text
                         ┌─────────────────────────┐
                         │       User / Browser    │
                         │ Text · Voice · Chat UI  │
                         └────────────┬────────────┘
                                      │ WebSocket / HTTP
                         ┌────────────▼────────────┐
                         │     Next.js Frontend    │
                         │ Chat · Actions · Memory │
                         │ Routing / System Pulse  │
                         └────────────┬────────────┘
                                      │
                         ┌────────────▼────────────┐
                         │      FastAPI Backend    │
                         │ Conversation Orchestr.  │
                         └───────┬─────────┬───────┘
                                 │         │
                    ┌────────────▼─┐   ┌───▼────────────────┐
                    │ Model Router │   │ Action & Memory    │
                    └──────┬───────┘   │ Management         │
                           │           └────┬─────────┬─────┘
                ┌──────────┴───────┐        │         │
        ┌───────▼──────┐   ┌───────▼──────┐ │  ┌──────▼───────┐
        │ Ollama       │   │ Gemini API   │ │  │ SQLite       │
        │ Qwen 3 8B    │   │ Cloud Model  │ │  │ Actions and  │
        │ Local        │   │              │ │  │ Memories     │
        └──────────────┘   └──────────────┘ │  └──────────────┘
                                            │
                                    ┌───────▼────────┐
                                    │ Reminder State │
                                    │ and Revisions  │
                                    └────────────────┘
```

The backend coordinates conversation generations, model routing, memory retrieval and action processing. SQLite stores conversation-related state, memories and reminder revisions. Ollama provides local inference; Gemini provides cloud inference when configured and reachable.

See `docs/ARCHITECTURE.md` for detailed component and sequence diagrams.

---

## Requirements

- macOS, Windows or Linux
- Python 3.11+
- Node.js 20+
- npm
- Ollama (recommended for local Qwen 3 8B inference)
- Gemini API key for cloud inference (optional; local mode works without it)

---

## 1. Configure the local model

Install Ollama from <https://ollama.com/download>, then run:

```bash
ollama pull qwen3:8b
ollama pull nomic-embed-text
ollama serve
```

If Ollama is already running, do not start a second server. Verify with:

```bash
ollama list
curl http://localhost:11434/api/tags
```

---

## 2. Configure the backend

```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

Open `backend/.env` and optionally set `GEMINI_API_KEY` to your own key. Never commit `.env` or share the key. The default model is `gemini-2.5-flash`; change `GEMINI_MODEL` if your account uses a different available model.

Start the API:

```bash
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

- API health: <http://localhost:8000/api/health>
- Interactive API docs: <http://localhost:8000/docs>

---

## 3. Start the frontend

Open a second terminal:

```bash
cd frontend
npm install
cp .env.local.example .env.local
npm run dev
```

Open <http://localhost:3000>. The frontend expects the backend at `http://localhost:8000` by default.

---

## 4. Run tests

From the backend folder with its virtual environment active:

```bash
pytest -q
```

---

## Demo walkthrough

Use this sequence when recording the demo video:

1. Send a normal question and show streaming output.
2. Send a long question, then quickly send a new instruction. Show that the earlier generation is cancelled and the newest instruction is handled.
3. Send `Remind me to call Rahul at 6 PM.` Then send `Actually, make that 7 PM.` Open Action Center and show the previous revision cancelled and the updated revision scheduled.
4. Send `Remember that my preferred backend programming language is Java.` Then correct it with `I now prefer Python for backend development. Remember this as my latest preference.` Ask YUNO for the current preference and show that it answers Python.
5. Ask YUNO to distinguish the older Java preference from the latest Python preference.
6. Send a temporary instruction such as `For this answer only, use bullet points.` Check that it is not added to persistent memory.
7. Open AI Routing or System Pulse to show provider status. Test local inference with Ollama and cloud inference after adding a Gemini key.
8. Demonstrate offline fallback by disconnecting network connectivity during a cloud request, while keeping the backend and Ollama running. Show that a local response is produced when the cloud request fails before any response text is streamed.
9. Show automated test results from `pytest -q`.

---

## Reminder behaviour and boundaries

Reminders are stored in SQLite and the scheduler transitions due, current revisions to `triggered`. They appear in the Action Center. This prototype does **not** send SMS, email, calendar invites or OS push notifications. It does not claim that an external notification was delivered. The local reminder state machine is implemented end to end and can be extended with a notification adapter later.

---

## Reliability testing notes

The following table summarizes manual observations made during development. See `docs/TESTING_REPORT.md` for the full test cases, evidence and follow-up work.

| Assignment scenario | Observed behaviour | Current assessment |
|---|---|---|
| User interrupts an ongoing response | The frontend ignored stale request output in exercised interruption scenarios. | Manual UI behaviour observed; backend cancellation and persistence should be validated separately. |
| User changes an instruction during execution | Newer instruction handling and generation version checks were exercised. | Continue testing rapid and concurrent requests. |
| Multiple requests arrive simultaneously | Rapid sequential requests were exercised; a full multi-connection concurrency test remains important. | Further validation required. |
| Network connectivity is lost during a request | Gemini logged `ReadTimeout`, then `ConnectError` on retry; YUNO returned a local-model response. | Manual offline fallback observed. |
| Same action is submitted more than once | Repeating an identical reminder produced Revision 1 as `cancelled` and Revision 2 as `scheduled`. | One active reminder observed; strict no-op idempotency is not yet demonstrated. |
| Memory retrieves outdated or conflicting information | YUNO recalled Java as the older preference and Python as the latest corrected preference. | Response-level conflict handling observed; database-level persistence should also be inspected. |

Do not treat an observed UI response as proof of database-level persistence or complete cancellation of underlying work. Distinguish manual observations, automated tests and unverified behaviour in the testing report.

---

## Architecture and technical documentation

- `docs/ARCHITECTURE.md` — component and sequence diagrams.
- `docs/TECHNICAL_DESIGN.md` — concurrency, memory, routing and privacy decisions.
- `docs/TESTING_REPORT.md` — test cases, observed results, failures and improvements.

---

## Troubleshooting

- **Frontend says backend offline:** ensure the API is running on port 8000. If using another host, set `NEXT_PUBLIC_API_URL` in `frontend/.env.local`.
- **Local model unavailable:** run `ollama serve`, then `ollama pull qwen3:8b`.
- **Embedding model unavailable:** run `ollama pull nomic-embed-text`. Memory still works with lexical retrieval if embeddings cannot be reached.
- **Gemini not selected:** check `GEMINI_API_KEY` and `GEMINI_MODEL` in `backend/.env`, then restart the API.
- **Browser voice input unavailable:** use a current Chrome browser and allow microphone permission. Voice features use browser APIs and require a secure context (localhost is accepted).
- **Port already in use:** stop the existing process or change the port and update the frontend API URL.

---

## Repository layout

```text
yuno-ai/
├── backend/
│   ├── app/                 # FastAPI, SQLite, action, memory and model routing
│   ├── tests/               # Reliability and memory tests
│   └── .env.example
├── frontend/
│   ├── app/                 # Next.js UI
│   └── .env.local.example
├── docs/                    # Architecture, technical design, test report
├── screenshots/             # README screenshots (add the named images here)
└── scripts/                 # Local developer helpers
```

---

## Assignment deliverables

- Working prototype
- Source code and setup instructions
- Architecture diagram
- Technical documentation
- Testing report
- Demo video

---

## Security

- Do not commit `.env`, `.env.local`, API keys, tokens or credentials.
- Keep `backend/.env` and `frontend/.env.local` local.
- Review screenshots before committing them to ensure they do not expose API keys, personal data, terminal secrets or private information.
- Use a dedicated demo database or remove personal test data before publishing the repository.

---

**Built as a technical assignment prototype for YUNO — Langent Pvt. Ltd.**
