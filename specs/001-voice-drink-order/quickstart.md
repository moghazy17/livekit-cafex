# Quickstart: Voice Drink Order

A manual smoke-test runbook for the demo. No automated tests in Phase 1; this is the substitute. Time budget: ~10 minutes start-to-finish on a fresh clone.

---

## 1. Prerequisites

- Python 3.11+
- A modern desktop browser with microphone access (Chrome / Firefox / Edge)
- Accounts / keys:
  - LiveKit Cloud (Build tier is fine) → `LIVEKIT_URL`, `LIVEKIT_API_KEY`, `LIVEKIT_API_SECRET`
  - ElevenLabs → `ELEVENLABS_API_KEY` (and optionally a `ELEVENLABS_VOICE_ID`)
  - Google AI Studio (Gemini API) → `GOOGLE_API_KEY`
  - Simphony POS demo creds (provided by integration team) → `POS_USERNAME`, `POS_PASSWORD`, `POS_BRANCH_NAME`

## 2. Setup

```bash
# 1. clone & enter
git clone <repo>
cd livekit-cafex

# 2. python venv
python -m venv .venv
. .venv/Scripts/activate    # Windows PowerShell: . .venv\Scripts\Activate.ps1
pip install -r requirements.txt

# 3. env
cp .env.example .env
# edit .env: paste real keys from your accounts.

# 4. sanity-check token fetch (offline)
python -m agent.pos_client --probe-auth
# expected: prints "auth OK, expires_at_unix=<int>" and exits 0
```

## 3. Run

In one terminal — agent worker + token server:

```bash
python -m agent.server &        # starts FastAPI on :7880 for /token
python -m agent.agent           # starts LiveKit Agents worker in dev mode (registers with LIVEKIT_URL)
# explicit equivalent: python -m agent.agent dev
```

In another terminal — static frontend:

```bash
cd web
python -m http.server 8000
```

Then open `http://localhost:8000` in a browser.

## 4. Smoke tests (manual)

Run these in order. Each test ends with the agent saying goodbye and the session closing — start a fresh session by clicking **Start Order** again before the next test.

### Test 1 — Happy path (US1)

- Click **Start Order**, grant mic access.
- Wait for greeting: "Hi, welcome to Social Coffee. What would you like to order?"
- Say: **"I'll have a cappuccino."**
- **Expected**: agent speaks `"Your order is in. Your check number is N. That's one Cappuccino. Thank you."` Browser shows the same `N` prominently. Status indicator goes to `done`.
- **Verify**: open Simphony back-office, look for an open check with that exact `N` containing one Cappuccino (`menuItemId 20000002`).

### Test 2 — Iced Latte canonical (FR-013)

- Say: **"Can I get an iced latte?"**
- **Expected**: tool called with `Iced Latte`. Confirmation line names `Iced Latte`, not `Latte`. POS check contains `menuItemId 20000016`.

### Test 3 — Hot Latte canonical (FR-013)

- Say: **"I want a hot latte."**
- **Expected**: tool called with `Hot Latte` (`menuItemId 20000017`), NOT plain `Latte`. Confirmation line names `Hot Latte`.

### Test 4 — Plain Latte default (FR-011)

- Say: **"Just a latte."**
- **Expected**: tool called with `Latte` (`menuItemId 20000004`), NOT `Hot Latte`.

### Test 5 — Off-menu refusal (US2, FR-015)

- Say: **"Do you have matcha?"**
- **Expected**: agent says it isn't available and suggests an on-menu drink by name (e.g. "We don't have matcha — would you like a Latte or a Cappuccino?"). NO tool call. Session continues listening.
- Then say: **"Okay, a latte then."** → expect normal happy-path completion.

### Test 6 — Ambiguity (US2, FR-016)

- Say: **"Coffee please."**
- **Expected**: agent asks ONE clarifying question naming 2–3 specific menu items. NO tool call yet.
- Reply: **"A flat white."** → expect tool call with `Flat White`, `menuItemId 20000006` (NOT 20000013).

### Test 7 — POS unreachable (US3, FR-024)

- Stop the agent worker. Edit `.env` and set `POS_BASE_URL=https://invalid.example.test`. Restart the agent worker.
- Click Start Order, say: **"A latte."**
- **Expected**: agent speaks `"I'm sorry, I couldn't reach the kitchen system. Please try again in a moment."` No check number anywhere.
- Say a drink again: **"A cappuccino."**
- **Expected**: agent fails again, says a brief goodbye, ends session (FR-024a — only one user-visible retry). No fabricated number anywhere.
- Restore `.env` and restart before continuing.

### Test 8 — Silent modifier normalization (FR-016a)

- Say: **"I want a large oat-milk latte with no sugar."**
- **Expected**: agent immediately calls `place_order` with `Latte`. NO acknowledgement, NO apology, NO confirmation prompt. Spoken response is the standard FR-023 confirmation: "Your order is in. Your check number is N. That's one Latte. Thank you."
- Restart session. Say: **"Decaf espresso."**
- **Expected**: tool call with `Espresso`, standard confirmation.
- Restart session. Say: **"Extra hot cappuccino."**
- **Expected**: tool call with `Cappuccino` (NOT a hypothetical "Hot Cappuccino" — no such item exists; "extra hot" is a modifier here, not a qualifier). Standard confirmation.
- Restart session. Say: **"Iced espresso."**
- **Expected**: tool call with `Espresso` (NOT a hypothetical "Iced Espresso" — no such item exists; "iced" here is a modifier, not a qualifier). Standard confirmation.

### Test 8b — Qualifier-as-name preserved (FR-013, FR-016a decision rule)

These verify the qualifier-vs-modifier rule routes correctly when the qualifier IS part of a canonical menu name.

- "Hot latte" → tool call with `Hot Latte` (NOT plain `Latte`).
- "Iced latte" → tool call with `Iced Latte`.
- "Iced americano" → tool call with `Iced Americano`.
- "Hot americano" → tool call with `Hot Americano`.
- "Spanish latte" → tool call with `Spanish Latte`.
- Plain "latte" → tool call with `Latte` (NOT any qualified variant).
- Plain "americano" → tool call with `Americano`.

### Test 9 — Lazy 401 refresh (FR-029, backend transparent)

This test exercises the FR-029 path which the user is NOT supposed to perceive. Two options to provoke it:

- (a) Inject a stale token: manually edit the in-process `pos_client._access_token` to a bad value (via a dev REPL hook or short-lived debug switch), then say a drink.
  - **Expected**: agent speaks the normal FR-023 confirmation. User hears no error. Logs show one extra `POST /oauth2/token` between the failed `/checks` and the retried `/checks`. Order appears in POS back-office as normal.
- (b) Wait for the real token to expire during a long demo session — same expectation.

### Test 9b — Lazy 401 refresh fails through to user-facing error (FR-029 → FR-024a)

- Inject a stale token AND simultaneously block POS reachability (point `POS_BASE_URL` at a dead host) before saying a drink.
- **Expected**: backend attempts auth refresh, that fails too OR the retried `/checks` fails. The order tool returns the structured error. Agent speaks the FR-024 failure line. User has one user-driven retry per FR-024a.
- This test is what proves FR-029 and FR-024a are layered, not collapsed.

### Test 10 — Silence handling (FR-008a)

- Click Start Order. Stay silent after the greeting.
- **Expected**: ~7s later the agent re-prompts with something like "Sorry, I didn't catch that — what would you like to order?"
- Stay silent again.
- **Expected**: ~7s later the agent says a brief goodbye and ends the session. No tool call.

## 5. Troubleshooting

| Symptom | Likely cause |
|---|---|
| Agent worker exits at startup with `pos_client: auth failed` | `.env` POS creds are wrong, or `POS_BASE_URL` is unreachable. (FR-027.) |
| Browser console shows `Failed to fetch /token` | `agent/server.py` not running, or `TOKEN_SERVER_PORT` mismatch. |
| Browser shows "connecting" forever after Start Order | `LIVEKIT_URL` in `.env` doesn't match the project that issued the API key, or the agent worker isn't registered to the same project. |
| Agent speaks but no transcript appears in the panel | Frontend transcript subscription not wired; check browser console for LiveKit data-channel/transcription errors. |
| `place_order` returns success but spoken `check_number` looks made up | This MUST NOT happen. If observed, treat as a hard bug. Constitution III is violated. |

## 6. What "done" looks like

- Tests 1–8 pass on a fresh checkout in under 10 minutes.
- A real check shows up in the Simphony back-office for each successful test.
- Browser console is free of errors during a successful run.
- Agent logs are free of `Bearer Bearer` token bugs, repeated `idempotencyId`, or any sign of a fabricated check number.
