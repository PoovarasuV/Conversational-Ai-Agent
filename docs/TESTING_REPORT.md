# YUNO AI — Testing Report

**Execution date:** 26 December 2026 (UTC environment date)
**Backend test command:** `cd backend && python -m pytest -q`
**Observed result:** `10 passed` (0 failed)

## Automated test results

| ID | Scenario | Test | Observed result |
|---|---|---|---|
| REL-01 | User changes a reminder from 6 PM to 7 PM | `test_latest_reminder_revision_wins` | Revision 1 becomes cancelled; revision 2 is the only scheduled revision. PASS |
| REL-02 | An older request finishes after a newer instruction | `test_stale_instruction_cannot_create_action` | Stale instruction version is rejected; no stale reminder is inserted. PASS |
| REL-03 | Simultaneous requests arrive | `test_simultaneous_instruction_versions_are_serialized` | Twelve concurrent writes receive unique ordered versions; only version 12 can commit an assistant response. PASS |
| REL-04 | Network fails before the first model token | `test_provider_network_failure_falls_back_before_first_token` | Router falls back to the configured secondary provider. PASS |
| REL-05 | Network fails after partial output | `test_provider_failure_after_partial_token_is_not_replayed` | Router raises an error instead of replaying the request and duplicating partial output. PASS |
| REL-06 | Same scheduled action is polled more than once | `test_action_fires_once` | First scheduler poll changes the current action to triggered; second poll makes no change. PASS |
| REL-07 | Stale AI response attempts to commit | `test_assistant_commit_rejects_old_version` | Database rejects old response and accepts only the latest version. PASS |
| MEM-01 | User corrects a stored preference | `test_memory_correction_overwrites_preference` | `I prefer Python` followed by `Actually, I prefer Java` leaves one memory with value `Java`; retrieval returns Java. PASS |
| ROUTE-01 | Privacy and complexity routing policy | `test_router_privacy_and_complexity` | Privacy-sensitive request remains local; complex request uses local when cloud is not configured. PASS |
| MEM-02 | Temporary instruction should not become persistent memory | `test_temporary_instruction_is_not_persisted` | One-off formatting instruction is not stored in the memory table. PASS |

## API smoke test

FastAPI application was imported and started with its test client. `GET /api/health` returned HTTP 200 and a valid health payload. In the test environment Ollama and Gemini were not configured, so the health payload correctly reported local model unavailable and cloud not configured.

## Failure observations and mitigations

1. **A stale request can finish after a newer request begins.** Mitigation: cancellation plus version validation before token forwarding and atomic version validation before assistant-response commit.
2. **Cancellation alone cannot guarantee action safety.** Mitigation: action revisions, action-head rows, `BEGIN IMMEDIATE`, current-version validation and conditional state transitions.
3. **A provider can fail after output has started.** Retrying on another provider could duplicate or contradict partial output. Mitigation: fallback is allowed only before the first token; after partial output, the request fails visibly and is not replayed.
4. **Embeddings may be unavailable.** Mitigation: memory retrieval falls back to token-overlap scoring; persistent memory remains usable.
5. **Multiple scheduler polls could race.** Mitigation: only the current action revision is selected and a conditional status update ensures one transition to triggered.

## Manual end-to-end checks for the local machine

These require the user's own Ollama installation and/or Gemini API key, and should be recorded in the demo video:

- Confirm the frontend connects to the FastAPI WebSocket.
- Verify actual streamed output from Qwen 3 8B.
- Add a Gemini key and verify cloud routing for a complex prompt.
- Use Chrome microphone permission to test speech-to-text and speech synthesis.
- Schedule a reminder a minute ahead and observe it transition to `triggered` in Action Center.

The automated test suite covers the deterministic safety and memory rules. Live provider, microphone and browser UI checks depend on the user's machine and credentials and are not represented as having been executed in this environment.

## Frontend validation note

The TSX/TypeScript source files passed a TypeScript transpilation syntax check. A full Next.js production build could not be run in this environment because `npm install` could not reach `registry.npmjs.org` (`EAI_AGAIN`, DNS/network resolution failure). Run `npm install` and `npm run build` on the development Mac after extracting the ZIP. This is an environment validation limitation, not an omitted frontend feature.
