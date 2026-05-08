# Manual Verification: Voice Drink Order

Use this file as the phase-by-phase acceptance record. Each phase should be verified before moving to the next phase.

## Phase 1: Setup

Status: implemented; local dependency resolution dry-run passed.

### Scope

- T001 repository skeleton exists.
- T002 Python dependencies are pinned in `requirements.txt`.
- T003 `.env.example` documents required configuration using `POS_*` names and contains no secrets.
- T004 `README.md` points to the quickstart, constitution, and spec.

### Steps

1. Confirm the skeleton exists:

   ```powershell
   Test-Path agent
   Test-Path agent\__init__.py
   Test-Path web
   Test-Path requirements.txt
   Test-Path .gitignore
   ```

   Expected: every command prints `True`.

2. Confirm `.gitignore` protects local secrets:

   ```powershell
   Select-String -Path .gitignore -Pattern '^\.env$'
   Select-String -Path .gitignore -Pattern '^!\.env\.example$'
   ```

   Expected: `.env` is ignored and `.env.example` remains trackable.

3. Confirm dependencies are pinned:

   ```powershell
   Get-Content requirements.txt
   ```

   Expected: every package line uses `==`.

4. Confirm the env template has no committed secrets:

   ```powershell
   Get-Content .env.example
   ```

   Expected: secret values are empty; non-secret defaults match `plan.md`.

5. Optional install smoke check:

   ```powershell
   python -m venv .venv
   . .venv\Scripts\Activate.ps1
   pip install -r requirements.txt
   ```

   Expected: install completes successfully.

### Evidence To Record

- Date verified:
- Verifier:
- `pip install -r requirements.txt` result:
- Notes:

## Phase 2: Foundational

Status: implemented; local non-credential checks and simulated 401 retry checks passed.

### Scope

- T005 menu single source of truth exists in `agent/menu.py`.
- T006 POS client implements startup auth, create-check, timeout, typed failure, and one-shot 401 refresh with a new idempotency id.
- T007 auth probe works.
- T008 `POST /token` mints LiveKit tokens.
- T009 startup fails fast if POS auth fails and shares `.env` loading.

### Steps

1. Confirm the menu module has exactly 12 items and excludes the bad duplicate id:

   ```powershell
   python -c "from agent.menu import MENU; assert len(MENU) == 12; assert all(i['menu_item_id'] != 20000013 for i in MENU); print('menu OK')"
   ```

   Expected: prints `menu OK`.

2. Confirm prompt rendering uses canonical names:

   ```powershell
   python -c "from agent.menu import get_menu_for_prompt; print(get_menu_for_prompt())"
   ```

   Expected: numbered list from `1. Espresso` through `12. Hot Americano`.

3. Confirm canonical lookup is strict and case-insensitive:

   ```powershell
   python -c "from agent.menu import find_item; assert find_item('latte')['menu_item_id'] == 20000004; assert find_item('small latte') is None; print('lookup OK')"
   ```

   Expected: prints `lookup OK`.

4. With a real `.env`, run the POS auth probe:

   ```powershell
   python -m agent.pos_client --probe-auth
   ```

   Expected: exits 0 and prints `auth OK, expires_at_unix=<int>`.

5. Run the token server and call `/token`:

   ```powershell
   python -m agent.server
   ```

   In another terminal:

   ```powershell
   Invoke-RestMethod -Method Post -Uri http://localhost:7880/token -ContentType application/json -Body '{}'
   ```

   Expected: response contains `token`, `url`, `room`, and `identity`.

6. Start the worker with bad POS credentials.

   Expected: process exits non-zero with a clear startup auth failure and does not register with LiveKit.

### Evidence To Record

- Date verified:
- Verifier:
- Auth probe result:
- `/token` result:
- Worker startup result:
- Notes:

## Phase 3: User Story 1

Status: pending implementation.

### Scope

- T010-T014 implement the LiveKit agent, fixed voice stack, rendered system prompt, `place_order` tool, greeting, success confirmation, and session end.
- T015-T018 implement the browser UI, LiveKit connection, transcript/status handling, and real check-number display.

### Steps

1. Start backend services with a real `.env`:

   ```powershell
   python -m agent.server
   python -m agent.agent
   ```

2. Serve the frontend:

   ```powershell
   Set-Location web
   python -m http.server 8000
   ```

3. Open `http://localhost:8000`, click Start Order, and grant microphone access.

   Expected: title reads `Social Coffee - Voice Order`; status moves through connecting states; agent says `Hi, welcome to Social Coffee. What would you like to order?`

4. Run quickstart Tests 1-4.

   Expected: each successful order speaks the exact FR-023 line, browser shows the same POS check number, and Simphony back-office has the matching open check and item id.

5. Inspect `agent/agent.py`, `agent/pos_client.py`, and `web/app.js`.

   Expected: check numbers only originate from the POS response path; the frontend does not fabricate fallback numbers.

### Evidence To Record

- Date verified:
- Verifier:
- Quickstart Test 1 result:
- Quickstart Test 2 result:
- Quickstart Test 3 result:
- Quickstart Test 4 result:
- POS check numbers observed:
- Notes:

## Phase 4: User Story 2

Status: pending implementation.

### Scope

- T019 confirms prompt rules for off-menu refusal, ambiguity, silent normalization, and qualifier handling.
- T020-T023 smoke-test those behaviors without adding Python utterance preprocessing.

### Steps

1. Read the rendered prompt in `agent/agent.py`.

   Expected: rules 1, 2, 4, and 5 from `plan.md` are present, including silent normalization and qualifier-vs-modifier wording.

2. Run quickstart Test 8.

   Expected: modifier requests call `place_order` directly with canonical item names, with no acknowledgement, apology, or confirmation prompt.

3. Run quickstart Test 8b.

   Expected: qualified canonical names route to the qualified items, while plain `latte` and `americano` route to unqualified canonical items.

4. Run quickstart Test 5.

   Expected: off-menu item is refused by name, an on-menu drink is suggested, and no tool call happens before the user selects an on-menu drink.

5. Run quickstart Test 6.

   Expected: exactly one clarifying question with 2-3 on-menu options, then normal completion after the user's answer.

### Evidence To Record

- Date verified:
- Verifier:
- Test 5 result:
- Test 6 result:
- Test 8 result:
- Test 8b result:
- Prompt changes made, if any:
- Notes:

## Phase 5: User Story 3

Status: pending implementation.

### Scope

- T024 implements user-visible POS failure handling and one user-driven retry.
- T025-T027 verify backend transparent 401 refresh and fall-through.
- T028 verifies startup auth failure.
- T029 audits anti-fabrication paths.

### Steps

1. Run quickstart Test 7 with unreachable POS.

   Expected: first failure says `I'm sorry, I couldn't reach the kitchen system. Please try again in a moment.`; second user-driven attempt fails, says goodbye, and ends the session. No check number appears.

2. Inject a stale token and run quickstart Test 9.

   Expected: user hears normal success confirmation; logs show one failed `/checks`, one `POST /oauth2/token`, and one retried `/checks` with a new UUID v4 idempotency id.

3. Inject a stale token and make POS unreachable, then run quickstart Test 9b.

   Expected: backend refresh/fallback fails through to structured tool error; user-visible retry quota starts; second failure ends the session.

4. Run quickstart Test 7 startup-auth variant with bad POS credentials.

   Expected: worker exits non-zero and does not register with LiveKit.

5. Audit check-number paths:

   ```powershell
   Select-String -Path agent\agent.py,agent\pos_client.py,web\app.js -Pattern 'check_number|checkNumber|confirmed_check'
   ```

   Expected: only `header.checkNumber` from a 2xx POS response can become a spoken or displayed check number.

### Evidence To Record

- Date verified:
- Verifier:
- Test 7 result:
- Test 9 result:
- Test 9b result:
- Startup auth failure result:
- Anti-fabrication audit notes:
- Notes:

## Phase 6: Edge Cases & Polish

Status: pending implementation.

### Scope

- T030 implements silence handling.
- T031-T034 verify remaining edge cases.
- T035 formats POS logs without PII or transcript content.
- T036 runs the full quickstart suite and records handoff notes.

### Steps

1. Run quickstart Test 10.

   Expected: first silence triggers one re-prompt around 7 seconds; second silence triggers goodbye and session end. No tool call.

2. Say `a latte and an americano`.

   Expected: agent asks for one drink at a time or asks the user to repeat one drink; no multi-item POS check is created.

3. Say `a latte... actually make it an iced latte`.

   Expected: final order resolves to `Iced Latte`.

4. Say `yes please` without a prior drink name.

   Expected: agent re-prompts for the drink and does not call `place_order`.

5. Close the browser tab while the agent is speaking a confirmation.

   Expected: agent logs the disconnect cleanly; existing POS check is left untouched.

6. Inspect POS logs.

   Expected: each POS request logs masked token, idempotency id, request status, and latency; logs contain no transcript content or PII.

7. Run the full `quickstart.md` suite on a fresh checkout.

   Expected: all 10 quickstart tests pass. Record any wording-only deviations in `quickstart-results.md` if needed.

### Evidence To Record

- Date verified:
- Verifier:
- Test 10 result:
- Edge case results:
- Log audit result:
- Full quickstart result:
- Notes:
