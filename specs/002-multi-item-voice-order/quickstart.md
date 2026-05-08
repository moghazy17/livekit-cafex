# Quickstart: Multi-Item Voice Order (Phase 2)

**Date**: 2026-05-08
**Plan**: [plan.md](./plan.md) | **Spec**: [spec.md](./spec.md)

This file is the manual smoke-test runbook for Phase 2. The format mirrors Phase 1's quickstart. No automated test suite is required (Constitution allows manual-only for the demo).

The Phase 1 prerequisites (Python env, env vars, LiveKit project, ElevenLabs/Google keys, Simphony POS reachability) carry over verbatim. Phase 2 adds no new env vars and no new prerequisites.

## Prerequisites

- Phase 1 demo runs locally end-to-end. (If `/specs/001-voice-drink-order/quickstart.md` test cases pass, you're good.)
- `.env` populated with the keys listed in `.env.example` (LiveKit, ElevenLabs, Google, POS_*).
- `python -m venv .venv && pip install -r requirements.txt` completed.
- A clean POS session is fine — Phase 2 does not require Phase 1 state.

## Start the demo

In two terminals (same as Phase 1):

```sh
# Terminal 1: agent worker + token-mint server
python -m agent.agent dev

# Terminal 2: static frontend
python -m http.server 8000 --directory web
```

Open `http://localhost:8000/` in a desktop browser. Click **Start Order**, grant microphone access, wait for the greeting.

## Test scripts

### Test 1 — composite multi-item utterance ("two lattes and an espresso")

**Goal**: Verify FR-201 (multi-item cart), FR-202 (quantity), FR-205 (single POST with `quantity` field), FR-206 (confirmation wording with item count), and the cart panel rendering (FR-301).

**Steps**:

1. Click **Start Order**. Hear the greeting.
2. Say: **"Two lattes and an espresso, that's it."**
3. Observe.

**Expected**:

- Cart panel shows two rows: `Latte × 2` and `Espresso × 1`.
- `total_quantity` indicator reads `3 items`.
- POS receives ONE `POST /checks` (look at the agent log line: `pos /checks status=200 latency_ms=...`).
- The `menuItems` array in that POST contains **two entries** — `{menuItemId: 20000004, quantity: 2}` and `{menuItemId: 20000001, quantity: 1}` — NOT three entries with `quantity: 1`. (Verify by adding a temporary log of the request body during build, or by inspecting the server-side trace if available.)
- Agent speaks: **"Your order is in. Your check number is [N]. That's 3 items. Thank you."**
- The check number on screen matches the spoken value.
- "New Order" button appears below the check number.
- Cart panel empties.

**Failure modes to watch**:

- Agent emitting three `add_to_cart` calls instead of two (one for each Latte) — would still produce the correct POS payload (the cart merges by canonical name), but is verbose. Log a finding if observed; not a hard failure.
- POS receives three line items instead of two (cart merge bug) — hard failure; investigate `Cart.add` merge logic.
- Item count spoken as "3 drinks" or "3 lattes" — the wording must be "items" per FR-206.

### Test 2 — read-back via `get_cart` ("what do I have so far?")

**Goal**: Verify FR-203 (cart read-back from real state, no hallucination).

**Steps**:

1. Click **Start Order**.
2. Say: **"I'd like a cappuccino and an iced latte."**
3. Wait for the agent's "Anything else?" response.
4. Say: **"What do I have so far?"**

**Expected**:

- Agent calls `get_cart` (visible in agent log: `function_tools_executed ... get_cart`).
- Agent speaks: **"You have a cappuccino and an iced latte — two drinks. Anything else?"** (or a clearly equivalent enumeration). The two items must be named correctly and the count must be 2.
- The cart panel shows exactly `Cappuccino × 1` and `Iced Latte × 1` — matches the agent's spoken read-back.
- The no-progress turn counter does NOT reset (the `get_cart` call is informational). Verify by chatting off-topic for the next 4 turns and confirming the re-prompt fires (Test 4).

**Failure modes**:

- Agent recites a different cart than what's on screen (hallucination) — hard failure.
- Agent reads back from conversational memory without calling `get_cart` (no log entry for `get_cart`) — hard failure on FR-203.

### Test 3 — removal ("remove the espresso")

**Goal**: Verify FR-204 (clear-and-decrement removal semantics) and the frontend update (FR-301, FR-302).

**Steps**:

1. Click **Start Order**.
2. Say: **"A latte, an espresso, and a cappuccino."**
3. Verify the cart panel shows three rows.
4. Say: **"Remove the espresso."**
5. Verify the cart panel updates.
6. Say: **"Remove a latte."** (Decrement form; cart had Latte × 1.)
7. Verify the cart panel updates.

**Expected**:

- After step 4: Espresso row is gone; only `Latte × 1` and `Cappuccino × 1` remain. Agent confirms briefly ("Removed the espresso. Anything else?").
- After step 6: Latte row is gone (decrement to 0 removed the entry); only `Cappuccino × 1` remains.
- The `remove_from_cart` tool is called with `quantity` arg: in step 4, no `quantity` (clear); in step 6, `quantity=1` (decrement). Confirm by inspecting the `function_tools_executed` log lines and looking at the args.

**Failure modes**:

- Step 6 clears the entry instead of decrementing (which has the same observable end state here — cart goes from `[Latte × 1]` to `[]`) but inspection of the tool args reveals the agent called with no `quantity`. Not a hard failure for this case (correct end state) but inconsistent with the prompt's instructions; flag as a finding.
- Asking to remove an item that isn't there ("remove the iced americano" when none in cart) — agent should say "There's no iced americano in your cart" and read back what's there, NOT call the tool successfully.

### Test 4 — checkout ("that's it") triggers single POST

**Goal**: Verify FR-205 (one POST per checkout), FR-207 (checkout phrase recognition), FR-206 (confirmation wording).

**Steps**:

1. Click **Start Order**.
2. Say: **"I'd like a flat white, two iced lattes, and a cappuccino."**
3. Wait for the agent's "Anything else?".
4. Say: **"That's it."**

**Expected**:

- Cart panel shows `Flat White × 1`, `Iced Latte × 2`, `Cappuccino × 1` before checkout.
- Agent calls `place_order()` exactly once. Log shows ONE `pos /checks status=200 ...` line.
- `menuItems` in the POST contains exactly THREE entries (one per canonical name; `Iced Latte` carries `quantity: 2`).
- Agent speaks: **"Your order is in. Your check number is [N]. That's 4 items. Thank you."** (4 = sum of 1 + 2 + 1).
- Cart panel empties.
- Check number renders as the largest visual element, with **New Order** button below.
- Session ends after the confirmation line plays.

**Variations to spot-check**:

- Try other checkout phrases: "checkout", "done", "place the order", "I'm finished". All should trigger `place_order`.
- Try ambiguous phrases that should NOT checkout: "ok", "yes" (alone). The agent should treat these as continuation, not checkout.

**Failure modes**:

- Two POSTs to `/checks` (one per item-add and one for checkout) — hard failure; cart-shaping tools must NOT call POS.
- Cart panel still showing items after the check overlay appears — publish-order bug; the cart-cleared event must fire before the check event (research §R-4).

### Test 5 — barge-in (interrupt mid-sentence)

**Goal**: Verify FR-401 (audio cutoff within ~300 ms), FR-402 (no resumption), and FR-403 (in-flight tool call survives).

**Steps**:

1. Click **Start Order**.
2. Say: **"I'd like a cappuccino, a latte, an espresso, an iced latte, and a hot americano."** (5 items — agent will likely give a longer confirmation.)
3. Wait until the agent starts speaking the confirmation. After about 1 second of agent speech, interrupt by saying: **"Actually, remove the cappuccino."**
4. Observe.

**Expected**:

- Agent's audio cuts off within ~300 ms of detected user speech (FR-401).
- The visual state indicator transitions from `speaking` to `listening`.
- Agent does NOT finish the interrupted sentence.
- Agent processes the new utterance: calls `remove_from_cart("Cappuccino")`, cart panel updates to remove the Cappuccino row.
- If any `add_to_cart` calls were still in flight when the interruption happened, their results persist in the cart (FR-403). Verify by inspecting the cart panel — all 5 originally-added items appear before the removal, then the Cappuccino is removed, leaving 4.

**Failure modes**:

- Audio doesn't cut off (interruption disabled by `allow_interruptions=False` somewhere) — verify Phase 1's `_build_session()` and ensure normal LLM turns use the framework default `True`.
- Cart loses items because an interruption canceled in-flight `add_to_cart` calls — hard failure on FR-403; the framework should not be canceling tool calls.

### Test 6 — quantity ceiling (qty > 5 confirmation)

**Goal**: Verify FR-202a (no silent qty > 5).

**Steps**:

1. Click **Start Order**.
2. Say: **"Ten lattes."**

**Expected**:

- Agent does NOT call `add_to_cart`.
- Agent asks something like: **"Did you say ten lattes? I can add up to five at a time — would you like me to split that?"**
- Cart panel remains empty.
- If the user says **"Yes, please."**, agent calls `add_to_cart("Latte", 5)` then either stops at 10 (cart cap) or asks the user to confirm an additional 5. Cart cannot exceed 10 total — agent must communicate the cap if the second add would exceed it.

**Failure modes**:

- Agent calls `add_to_cart("Latte", 10)` and the tool happily accepts — hard failure; the tool MUST reject `quantity > 5` per the contract.
- Agent calls the tool with `quantity = 5` silently without confirming — soft failure; the rule is to ask first.

### Test 7 — cart cap (10 items)

**Goal**: Verify FR-208 (cart cap).

**Steps**:

1. Click **Start Order**.
2. Say: **"Five lattes."** → cart has Latte × 5.
3. Say: **"Five more cappuccinos."** → cart has Latte × 5 and Cappuccino × 5; total 10.
4. Say: **"Add an espresso."**

**Expected**:

- Steps 2 and 3 succeed; cart panel reads as expected.
- Step 4: agent does NOT add the espresso. Agent says something like: **"You're already at 10 items, the most I can fit on one check. Want to check out?"**
- Cart panel still shows Latte × 5 and Cappuccino × 5; no Espresso row appears.

**Failure modes**:

- Cart shows 11 items — hard failure on FR-208. The `add_to_cart` tool's cap check is broken.

### Test 8 — checkout failure with cart preserved

**Goal**: Verify edge-case "Checkout failure (POS down)" — the cart MUST survive across the FR-024a one-retry path.

**Setup**:

- Temporarily make the POS unreachable. Easiest: block outbound to the POS host (firewall rule, or set `POS_BASE_URL` to `https://127.0.0.1:1` in `.env` and restart the agent).

**Steps**:

1. Click **Start Order**.
2. Say: **"A latte and a cappuccino. That's it."**
3. Observe failure.
4. Restore POS connectivity (lift the firewall rule, restart agent with the real `POS_BASE_URL`).

   **Note**: restarting the agent kills the current session — the cart is lost. To test the in-session retry path, briefly toggle the POS reachability without restarting the agent. If that's not feasible, skip step 4 and verify only that the failure path cleanly preserves cart state until session end.

5. (Without restarting the agent) say: **"That's it."** again.

**Expected**:

- Step 3: Agent speaks the failure line ("I'm sorry, I couldn't reach the kitchen system. Please try again in a moment."). NO check number appears on screen. Cart panel STILL shows `Latte × 1` and `Cappuccino × 1` (cart preserved per FR-205 / Edge Cases).
- Step 5: If POS recovered, agent calls `place_order` again with the SAME 2-item cart, gets a real check number, speaks the confirmation, cart clears, check overlay appears.
- If POS still fails on the second attempt: agent speaks the failure line again, then a brief goodbye, session ends, cart is discarded. (Phase 1 FR-024a behavior carried over.)

**Failure modes**:

- Cart panel clears after the first failure — hard failure; `place_order` failure must preserve the cart.
- Second attempt fabricates a check number — Constitution III hard failure; check the `pos_client._parse_check_response` path.

### Test 9 — silence handling (Phase 1 inheritance)

**Goal**: Verify Clarifications Q2 — Phase 1's silence handling carries through, no Phase 2 90-second rail.

**Steps**:

1. Click **Start Order**. Hear the greeting.
2. Say nothing for ~7 seconds.
3. Hear the agent's reprompt: **"Sorry, I didn't catch that — what would you like to order?"**
4. Say nothing for ~7 more seconds.

**Expected**:

- Step 3 reprompt fires.
- Step 4 ends the session. Agent says: **"Thank you. Goodbye."** Session disconnects (the room shows `Disconnected`).
- The session ends at ~14 seconds total silence — NOT at 90 seconds.

**Failure modes**:

- Session keeps listening past 14 seconds — verify FR-211 was indeed removed from the implementation and Phase 1's silence timer is the only one running.
- No reprompt after 7 seconds — Phase 1 silence handler is broken; investigate the `silence_timeout` task in `entrypoint`.

### Test 10 — no-progress re-prompt (FR-210)

**Goal**: Verify the new no-progress safety rail.

**Steps**:

1. Click **Start Order**. Hear the greeting.
2. Have an off-topic conversation for FOUR consecutive user turns. For example:
   - User: "How's the weather?"
   - User: "Are you a robot?"
   - User: "What time is it?"
   - User: "Tell me a joke."
3. On the FIFTH user turn, say something neutral: **"So... yeah."**

**Expected**:

- During turns 1–4, the agent responds politely but does not place any orders.
- On the agent's response after turn 5 (i.e., the 5th agent turn after the 5th user turn), the agent injects the steering nudge: **"Would you like to order something from the menu?"** (or equivalent).
- If the user then orders ("a latte, please"), the agent calls `add_to_cart` — the no-progress counter resets.
- The nudge does NOT fire again on subsequent non-progressing turns until a progressing tool call has fired and re-armed the rail.

**Failure modes**:

- Nudge never fires — investigate `no_progress_turn_count` increment logic in `entrypoint`.
- Nudge fires every turn — re-arming logic is wrong; the flag should set to `False` after firing and only re-arm on a progressing tool execution.

## Acceptance criteria

Phase 2 is "demo ready" when:

- Tests 1, 2, 3, 4, 5 (the user's headline tests) all pass cleanly.
- Tests 6, 7, 8, 9, 10 (the safety rails) all pass.
- The frontend visual states (idle, listening, thinking, speaking) are observably distinct during a normal order.
- The "New Order" button after checkout returns the page to a clean idle state and a fresh "Start Order" click opens a new session with an empty cart.

If any test reveals a hard failure, fix before merging. Soft findings (verbosity, wording variations within the prompt's allowed range) can ship with a note.
