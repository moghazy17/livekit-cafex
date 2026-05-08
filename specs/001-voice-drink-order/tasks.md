# Tasks: Voice Drink Order

**Input**: Design documents from `specs/001-voice-drink-order/`
**Prerequisites**: plan.md (✓), spec.md (✓), research.md (✓), data-model.md (✓), contracts/ (✓)
**Tests**: Manual smoke tests only (Phase 1, per user input). No automated tests in this task list — `quickstart.md` is the test plan.

**Organization**: Tasks are grouped by user story so the P1 happy path can ship as the MVP without P2/P3 work landing first. The order respects all the deviation decisions captured in plan.md (silent normalization, lazy 401 refresh, FR-029 vs FR-024a as distinct mechanisms, POS_* env naming, FR-023 wording, 12-item menu).

## Format: `[ID] [P?] [Story] Description`

- **[P]**: Can run in parallel (different files, no dependencies on tasks not yet complete)
- **[Story]**: US1 (P1 happy path), US2 (P2 off-menu/ambiguous), US3 (P2 POS-failure honesty), or `Foundation`/`Polish` (cross-cutting)

## Path conventions (from plan.md)

- Backend: `agent/` (Python). Files: `agent/menu.py`, `agent/pos_client.py`, `agent/agent.py`, `agent/server.py`.
- Frontend: `web/`. Files: `web/index.html`, `web/app.js`, `web/styles.css`.
- Config: `.env.example` at repo root, `requirements.txt` (or `pyproject.toml`), `README.md`.

---

## Phase 1: Setup

**Purpose**: Bootstrap the repo so subsequent phases have somewhere to put code.

- [X] **T001** Create directory layout per plan.md: `agent/` (with `__init__.py`), `web/`, plus a top-level `requirements.txt` and `.gitignore` (must include `.env`).
- [X] **T002** [P] Add `requirements.txt` listing pinned versions for: `livekit-agents`, `livekit-plugins-elevenlabs`, `livekit-plugins-google`, `livekit-plugins-silero`, `livekit-api`, `httpx`, `fastapi`, `uvicorn`, `python-dotenv`. (Lock to known-good versions; document choices in commit message.)
- [X] **T003** [P] Create `.env.example` at repo root with the keys listed in plan.md "Configuration" section. Use `POS_*` naming (D-5). Empty values for secrets, sensible non-secret defaults (e.g. `POS_BASE_URL=https://integracore.acthosts.com`, `POS_RVC_REF=60`, `POS_TENDER_ID=1002`). Constitution V: never commit `.env`.
- [X] **T004** [P] Create top-level `README.md` with: brief description, run instructions pointing to `quickstart.md`, links to constitution and spec.

**Checkpoint**: Empty skeleton committed; pip install works.

---

## Phase 2: Foundational

**Purpose**: Single-source-of-truth for menu (Constitution IV) + POS client + token-mint endpoint. These block ALL user stories.

⚠️ **CRITICAL**: No US-level work begins until this phase passes a smoke check.

- [X] **T005** [Foundation] Create `agent/menu.py` with the 12-item `MENU` list per data-model.md. Verify NO entry has `menu_item_id == 20000013` (FR-014). Implement `get_menu_for_prompt() -> str` (numbered list, canonical names) and `find_item(name: str) -> dict | None` (case-insensitive exact match against `name`).
- [X] **T006** [Foundation] Create `agent/pos_client.py` with:
  - Module-level state for the access token (per data-model.md `PosToken`).
  - `async def authenticate() -> None`: POSTs to `${POS_BASE_URL}/oauth2/token` with body `{userName, password, branchName}` from env. On non-2xx, raise loudly. Sets the module-level token. Called once at startup.
  - `async def create_check(menu_item_id: int) -> dict`: builds the `/checks` body per `contracts/pos.simphony.md`, generates a fresh `uuid.uuid4().hex` for `idempotencyId`, POSTs with the Simphony headers and bearer auth, returns `{check_number, status}` parsed from `header.checkNumber` / `header.status`. 5-second total `httpx.Timeout`. Raises a typed exception on non-2xx (other than 401), transport error, or timeout.
  - **FR-029 implementation (D-1, D-6)**: on HTTP 401 from `/checks`, internally call a private helper that re-authenticates ONCE then retries the POST ONCE with a NEW UUID v4 idempotency id (per research R-5). No third retry, no loop. If the retry also returns non-2xx (including 401) or times out, raise the same typed POS-failure exception that the agent maps to `{"error": "POS request failed"}`.
- [X] **T007** [Foundation] [P] Add `agent/__main__.py` (or expose a `--probe-auth` CLI in `pos_client.py`) so `python -m agent.pos_client --probe-auth` exits 0 after a successful `authenticate()` and prints `auth OK, expires_at_unix=<int>`. This satisfies the quickstart "Setup step 4" smoke check.
- [X] **T008** [Foundation] Create `agent/server.py` (FastAPI) implementing `POST /token` per `contracts/token.endpoint.md`. Mints a LiveKit access token via `livekit-api` with grants `roomJoin`, `canPublish`, `canSubscribe`. Permissive CORS. Returns `{token, url, room, identity}`. Reads `LIVEKIT_URL`, `LIVEKIT_API_KEY`, `LIVEKIT_API_SECRET` from env; refuses to start if missing.
- [X] **T009** [Foundation] Wire startup behavior: when the agent worker boots (whatever the LiveKit Agents 1.x bootstrap entrypoint is — see research R-1, R-3), `await pos_client.authenticate()` synchronously. If it raises, the process exits non-zero with a loud log line (FR-027). Co-locate or sequence so the FastAPI server (`server.py`) and agent worker share the same `.env` and the same Python process or paired processes per plan.md.

**Checkpoint**: Auth probe passes; `POST /token` returns a valid LiveKit token; agent worker registers with LiveKit Cloud. Constitution V/VII gates: env-loaded, fail-fast on missing keys, lazy 401 path implemented.

---

## Phase 3: User Story 1 — Order a clearly named drink by voice (P1) 🎯 MVP

**Goal**: Speak a clean drink name → real check number returned and read back.

**Independent test**: Quickstart Tests 1, 2, 3, 4 pass.

### Implementation for US1

- [X] **T010** [US1] Create `agent/agent.py` with the LiveKit Agent definition: STT = ElevenLabs Scribe (real-time), LLM = Gemini 2.5 Flash-Lite via the LiveKit Google plugin (per research R-1; fall back to direct `google-genai` only if tool-call reliability fails smoke testing), TTS = ElevenLabs Flash v2.5 with the voice id from `ELEVENLABS_VOICE_ID` (default `Rachel` per research R-2), VAD = Silero (default).
- [X] **T011** [US1] Render the system prompt at agent startup by inserting `menu.get_menu_for_prompt()` into the prompt template from plan.md "System Prompt" section. The template MUST be the post-deviation version (silent normalization rule 1, qualifier-vs-modifier rule 2, FR-023 confirmation wording, no acknowledgement step). Constitution IV: this is the only place the menu is rendered for the LLM.
- [X] **T012** [US1] Register the `place_order` LLM tool per `contracts/place_order.tool.md`. Tool body: validate `menu_item_name` against `menu.find_item()` case-insensitively; if `None`, return `{"error": "Item not on menu"}` (FR-022, safety net). Otherwise `await pos_client.create_check(item.menu_item_id)`; on success return `{"check_number": <int>, "item_name": <canonical>, "status": "open"}`; on POS-failure exception return `{"error": "POS request failed"}`.
- [X] **T013** [US1] On agent join: speak the FR-007 greeting verbatim ("Hi, welcome to Social Coffee. What would you like to order?") then transition to listening.
- [X] **T014** [US1] On a successful `place_order` return: speak the FR-023 confirmation verbatim ("Your order is in. Your check number is [N]. That's one [item name]. Thank you."), then end the session per research R-3 (await TTS playout, then framework session-close). FR-006.
- [X] **T015** [US1] Create `web/index.html`: title bar "Social Coffee — Voice Order" (FR-001), Start Order button (FR-002), status indicator with the six states from FR-003, transcript panel container, prominent check-number display area (FR-005). Tailwind via CDN optional. Constitution IX: minimal markup.
- [X] **T016** [US1] Create `web/app.js`: vanilla JS using `livekit-client` (CDN). Flow: click Start Order → POST `/token` → connect to LiveKit room with returned token → subscribe to agent audio track → render local mic state. Update status indicator on each LiveKit event (Connecting, Connected, Disconnected). Render the transcript panel from LiveKit transcription events.
- [X] **T017** [US1] On confirmation (detect either via the agent's data-channel publication of the check number OR by parsing the agent transcript): display the check number prominently and transition the status indicator to `done`. Constitution III: NEVER fabricate a number client-side; only display values that came from the agent.
- [X] **T018** [US1] [P] Create `web/styles.css` (or Tailwind utility classes inline in `index.html`) for minimal layout: title bar, button, status pill, transcript scroller, big check-number panel.

**Checkpoint**: Quickstart Tests 1–4 pass end-to-end against the live POS. Constitution gates I, II, III, IV, IX pass smoke check.

---

## Phase 4: User Story 2 — Off-menu refusal & ambiguity handling (P2)

**Goal**: Agent never invents items; redirects to closest on-menu drink for off-menu requests; asks one clarifying question for ambiguous utterances.

**Independent test**: Quickstart Tests 5, 6 pass. Plus Test 8 (silent normalization) and Test 8b (qualifier-as-name) which exercise FR-016a's silent normalization rule and the qualifier-vs-modifier decision rule.

### Implementation for US2

- [X] **T019** [US2] Confirm system prompt rules 3, 4, and the silent-normalization rules 1+2 from plan.md are loaded. No code change beyond the prompt — the LLM enforces these. (Constitution X.)
- [X] **T020** [US2] **Silent modifier normalization smoke test (FR-016a per D-2)**: run quickstart Test 8 ("small latte", "decaf espresso", "extra hot cappuccino", "iced espresso", "americano no sugar") and verify the agent calls `place_order` directly with the normalized canonical name, with NO acknowledgement turn, NO apology, NO confirmation prompt. If the LLM volunteers an acknowledgement, tighten the system prompt rule 1 wording (do NOT add a code path).
- [X] **T021** [US2] **Qualifier-vs-modifier smoke test (FR-013, FR-016a decision rule)**: run quickstart Test 8b ("hot latte", "iced latte", "iced americano", "hot americano", "spanish latte", plain "latte", plain "americano") and verify each routes to the correct canonical menu item per the decision rule. Tighten the prompt's rule 2 wording if any case fails.
- [X] **T022** [US2] **Off-menu refusal smoke test (FR-015)**: run quickstart Test 5. Verify agent names the off-menu item explicitly ("we don't have matcha") and suggests an on-menu drink by canonical name. No tool call.
- [X] **T023** [US2] **Ambiguity smoke test (FR-016)**: run quickstart Test 6. Verify exactly ONE clarifying question listing 2–3 specific menu items. After user's answer, verify normal happy-path completion.

**Checkpoint**: Quickstart Tests 5, 6, 8, 8b pass. Constitution X confirmed.

---

## Phase 5: User Story 3 — POS or auth failure without lying (P2)

**Goal**: When the POS is unreachable, slow, or rejects the call, the agent says so honestly and never speaks a fabricated check number. Two distinct retry layers are correctly implemented and observable.

**Independent test**: Quickstart Tests 7, 9, 9b pass. Constitution III gate.

### Implementation for US3

> **D-6 separation**: T024 covers FR-024a (user-facing). T025 + T026 cover FR-029 (backend transparent). These are NOT collapsed into a single error-handling task.

- [X] **T024** [US3] **FR-024a user-facing failure flow**: in `agent/agent.py` (or via system prompt rule 7) wire the agent to (a) speak the FR-024 line on ANY structured `{"error": ...}` from `place_order`, (b) stay listening for one user-driven retry, (c) on the second failure speak a brief goodbye and end the session. The agent does NOT auto-retry on the user's behalf; the user must speak again. Smoke test: quickstart Test 7. Tracked counter: `pos_failure_count` per data-model.md `VoiceSession`. (FR-024, FR-024a.)
- [X] **T025** [US3] **FR-029 backend transparent 401 refresh** (already partly implemented in T006): verify `pos_client.create_check()` on a 401 (a) re-authenticates exactly once via `POST /oauth2/token`, (b) generates a NEW UUID v4 idempotency id (research R-5, Constitution VI), (c) retries the original `/checks` POST exactly once with the new token, (d) does NOT loop on a second 401 — surfaces it as a typed POS-failure exception. The user hears no error in the happy path; only logs reveal the refresh.
- [X] **T026** [US3] **FR-029 happy-path smoke test**: quickstart Test 9. Inject a stale token; verify the agent speaks normal FR-023 confirmation, logs show one extra `POST /oauth2/token` between the failed and retried `/checks`, and the order appears in the POS back-office.
- [X] **T027** [US3] **FR-029 → FR-024a fall-through smoke test**: quickstart Test 9b. Inject stale token AND make POS unreachable; verify the order tool returns the structured error, agent speaks the FR-024 line, FR-024a's user-driven retry quota begins, second failure ends the session. This test is what proves the two retry layers are layered, not collapsed.
- [X] **T028** [US3] **Auth-failure-at-startup smoke test (FR-027)**: with bad POS credentials in `.env`, verify the agent worker exits non-zero with a clear log line and does NOT register with LiveKit. (Constitution V, FR-027.)
- [X] **T029** [US3] **Anti-fabrication audit (Constitution III, FR-021)**: read every code path that can produce `check_number` (in `agent.py`, `pos_client.py`, `web/app.js`) and confirm by inspection that no fallback, default, cached, or guessed value can ever be substituted. The only path to a `check_number` is `header.checkNumber` from a 2xx POS response.

**Checkpoint**: Quickstart Tests 7, 9, 9b pass. Constitution III gate explicitly audited.

---

## Phase 6: Edge Cases & Polish

**Purpose**: Cover the spec's edge cases that don't belong to a single user story, plus quickstart's silence-handling test.

- [X] **T030** [Polish] **FR-008a silence handling** in `agent/agent.py`: implement the wall-clock timer per research R-4 — ~7s of no usable speech triggers a re-prompt; another ~7s triggers a brief goodbye and session end. NOT a tool call. Smoke test: quickstart Test 10.
- [X] **T031** [P] [Polish] **Multi-drink-utterance handling** (Edge Case): system prompt already directs the agent to ask the user to order one drink at a time. No code change. Smoke test by saying "a latte and an americano"; verify the agent picks one and asks to confirm OR asks to repeat one drink. Tighten prompt wording if behavior is wrong.
- [X] **T032** [P] [Polish] **Drink-named-twice-in-different-forms** (Edge Case): say "a latte... actually make it an iced latte"; verify the agent resolves to `Iced Latte`. Already covered by silent-normalization Test 8 mid-stream change; explicit smoke check here.
- [X] **T033** [P] [Polish] **"yes/please/thanks" without a drink name** (Edge Case): say "yes please"; verify the agent re-prompts for the drink rather than calling the tool.
- [X] **T034** [P] [Polish] **User abandons mid-order** (Edge Case): close the browser tab while the agent is speaking confirmation; verify the agent process logs the disconnect cleanly and the open check in the POS is left untouched (no rollback by design).
- [X] **T035** [P] [Polish] Cleanly format logs: every POS request logs the masked-token, idempotency id, request status, latency. No PII, no transcript content. (Aligns with Constitution observability spirit without violating XI.)
- [X] **T036** [Polish] Run the full `quickstart.md` test suite end-to-end on a fresh checkout. All 10 tests must pass. Document any minor wording-only deviations from acceptance scenarios in a `quickstart-results.md` (out of scope for this commit) for the demo handoff.

---

## Dependencies & Execution Order

### Phase dependencies

- **Setup (Phase 1)**: no dependencies.
- **Foundational (Phase 2)**: depends on Setup. BLOCKS all user stories.
- **US1 (Phase 3)**: depends on Foundational.
- **US2 (Phase 4)**: depends on Foundational. Largely additive smoke checks against US1's prompt.
- **US3 (Phase 5)**: depends on Foundational; T024 (FR-024a flow) overlaps the same `agent.py` file as US1's T010–T014 — sequence them or stage carefully.
- **Polish (Phase 6)**: depends on at least US1 + US3 being complete (silence handling intersects session lifecycle).

### Within each user story

- US1: T010 → T011 → T012 → T013, T014 (sequential, same file `agent.py`); T015, T016, T017, T018 in `web/` parallel-able with backend.
- US2: pure smoke tests once Phase 3 is done; T019 is a no-op verification, T020–T023 can run in any order.
- US3: T024 must come after US1's `agent.py` is structurally in place. T025–T028 are smoke tests; T029 is a code-review pass.

### Parallel opportunities

- All [P]-marked tasks within a phase can run in parallel.
- Frontend (T015–T018) can be built in parallel with backend US1 work (T010–T014).
- Constitution audits (T029, T035) can be done in parallel with Polish smoke tests.

---

## Strategy

### MVP first (US1 only)

1. T001–T009 (Setup + Foundational).
2. T010–T018 (US1).
3. Quickstart Tests 1–4 pass → demo-able MVP. Constitution gates I, II, III, IV, IX, XI passed.

### Incremental delivery

- After MVP: layer in US2 smoke tests (T019–T023) → demonstrate correctness on edge inputs.
- Then US3 (T024–T029) → prove anti-fabrication and the two retry layers.
- Then Polish (T030–T036) → silence handling, edge cases, full quickstart run.

---

## Notes

- **No automated test files**. The `tests/` directory does not exist in this plan; per Constitution and per user input, smoke testing is via `quickstart.md` only.
- **Constitution gates** are revisited at each phase checkpoint; any failure blocks progression.
- **D-6 reminder**: T024 (FR-024a, user-facing) and T025/T026 (FR-029, backend transparent) are intentionally separate tasks. Do not collapse.
- **Silent-normalization is an LLM behavior**, not Python code. T020 and T021 are smoke tests, not implementations. If the LLM misbehaves, tighten prompt wording — do NOT add Python pre-processing of the utterance.
- **No `place_order` retry loop** anywhere. The 401 refresh in T006 is a one-shot. The user-driven retry in T024 is a one-shot. There are no other retries.
