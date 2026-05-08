---
description: "Task list for Multi-Item Voice Order (Phase 2)"
---

# Tasks: Multi-Item Voice Order (Phase 2)

**Input**: Design documents from `specs/002-multi-item-voice-order/`
**Prerequisites**: plan.md, spec.md, research.md, data-model.md, contracts/, quickstart.md
**Tests**: No automated tests — Phase 2 is manual-only per Constitution and per user input. Test scripts live in `quickstart.md`.

**Organization**: Tasks are grouped by user story so each priority slice can be implemented and demoed independently. Phase 2 is **additive on top of the working Phase 1 codebase** — the existing files in `agent/` and `web/` are modified in place; one new file (`agent/cart.py`) is introduced.

## Format: `[ID] [P?] [Story?] Description`

- **[P]**: Can run in parallel (different files, no dependencies on incomplete tasks)
- **[Story]**: Maps to spec.md user stories — `[US1]` Multi-item cart (P1), `[US2]` Quantities (P1), `[US3]` Frontend (P2), `[US4]` Barge-in (P3), `[US5]` Safety rails (P3)
- All file paths are repo-relative.

## Path Conventions

Phase 2 reuses the Phase 1 layout — two top-level directories `agent/` and `web/`. No new top-level directories.

```text
agent/
├── menu.py            (unchanged)
├── pos_client.py      (modified — multi-item create_check)
├── cart.py            (NEW — Cart dataclass + JSON helpers)
├── agent.py           (modified — 4-tool surface, prompt, rails)
└── server.py          (unchanged)

web/
├── index.html         (modified — cart panel, state indicator, New Order)
├── app.js             (modified — cart events, state attrs, reset)
└── styles.css         (modified — state visuals, cart panel layout)

specs/002-multi-item-voice-order/   (this feature's design docs)
README.md                            (modified — Phase 2 test scripts appended)
```

---

## Phase 1: Setup (Shared Infrastructure)

**Purpose**: Confirm Phase 1 baseline works and capture starting state. Phase 2 adds no new deps and no new env vars.

- [ ] T001 Verify Phase 1 demo runs end-to-end on the developer machine: start `python -m agent.agent dev` and `python -m http.server 8000 --directory web`, complete one Phase 1 single-drink order in the browser, confirm the POS check appears. If this fails, fix Phase 1 before continuing — Phase 2 builds on it. Source of truth: `specs/001-voice-drink-order/quickstart.md`.
- [X] T002 Confirm `.env` has all Phase 1 keys populated (LiveKit, ElevenLabs, Google, POS_*) — Phase 2 needs the same set; see `.env.example` (no changes required).
- [X] T003 [P] Verify pinned `livekit-agents` and `livekit-client` versions support agent participant attributes (the `lk.agent.state` mechanism, per research §R-1). If they do not, the Phase 2 implementation falls back to the `voice-order.state` data-channel topic — note which path is in effect for use by T031 / T044.

**Checkpoint**: Phase 1 baseline is healthy and the agent-state propagation path is identified.

---

## Phase 2: Foundational (Blocking Prerequisites)

**Purpose**: Cart data structure, POS client signature change, and per-session state scaffolding. Every user story below depends on these.

**⚠️ CRITICAL**: No user-story phase work begins until this phase is complete.

- [X] T004 [P] Create `agent/cart.py` with the `Cart` dataclass per `data-model.md` § "Entity: Cart". Implement `_items: OrderedDict[str, int]`, `add(name, quantity)` with validation order (per-call ceiling 5, cart cap 10, then mutate; merge by summing into existing entry), `remove(name, quantity=None)` with clear-vs-decrement branches and the not-present / over-quantity errors, `total_quantity()`, `is_empty()`, `to_payload_items() -> list[tuple[str, int]]` (insertion order preserved), and `to_json() -> dict` shaped exactly as `contracts/data_channel.md` § `voice-order.cart` payload. Define typed exception classes `CartItemNotPresentError`, `CartQuantityError`, `CartCapError` for callers to catch. Module-level constants: `CART_MAX_TOTAL_QUANTITY = 10`, `ADD_QUANTITY_PER_CALL_MAX = 5`. No `menu` import — canonical-name validation is the calling tool's job.
- [X] T005 [P] Modify `agent/pos_client.py`:`_check_body` to accept `items: list[tuple[int, int]]` instead of a single `menu_item_id`. Build `menuItems` as `[{"quantity": qty, "menuItemId": mid} for mid, qty in items]`. Header and tenders unchanged (`tender.amount = 1` stays; we do not compute totals — Constitution XIII). Reject empty `items` with `ValueError`. Per `contracts/pos.simphony.md`.
- [X] T006 Modify `agent/pos_client.py`:`_post_check` to accept `items: list[tuple[int, int]]` instead of `menu_item_id`. Pass through to `_check_body`. Logging line preserved (status, latency_ms, idempotency_id, masked token); add `item_count` log field reading `sum(qty for _, qty in items)` for visibility into multi-item POSTs. Depends on T005.
- [X] T007 Modify `agent/pos_client.py`:`create_check` signature to `async def create_check(items: list[tuple[int, int]]) -> dict[str, Any]`. The `try` block, `asyncio.timeout(5.0)`, the 401-refresh-and-retry-once flow, and `httpx.AsyncClient` lifecycle are unchanged. The 401-refresh retry uses the SAME `items` list and a FRESH idempotency id (Constitution VI; verified by T006's idempotency log). Update `_parse_check_response` to also accept `items` and compute `item_count = sum(qty for _, qty in items)` from the request, returning `{"check_number", "item_count", "status"}`. Depends on T005, T006.
- [X] T008 Replace the `SYSTEM_PROMPT_TEMPLATE` constant in `agent/agent.py` with the Phase 2 multi-item system prompt verbatim from `plan.md` § "System Prompt for Phase 2" (rules 1–13). The `{menu_list}` slot is still filled by `menu.get_menu_for_prompt()` at startup. Greeting (`GREETING`), failure line (`POS_FAILURE_LINE`), silence reprompt (`SILENCE_REPROMPT`), goodbye (`GOODBYE`), and `SILENCE_TIMEOUT_SECONDS` constants are unchanged.
- [X] T009 Modify `SocialCoffeeAgent.__init__` in `agent/agent.py` to instantiate `self._cart = Cart()`. Import `Cart` from `agent.cart`. The agent instance is per-`JobContext` so cart isolation is automatic. Depends on T004.
- [X] T010 Modify the `entrypoint` function in `agent/agent.py` to add three new closure-state variables alongside the existing Phase 1 ones (`silence_reprompted`, `pos_failure_count`, `close_on_next_reply`, etc.):
  - `no_progress_turn_count: int = 0`
  - `no_progress_reprompt_armed: bool = True`
  - `progressing_tool_fired_this_turn: bool = False`
  Define the constant `PROGRESSING_TOOLS = frozenset({"add_to_cart", "remove_from_cart", "place_order"})` at module level. These flags are READ by the cart-tool handlers (T020, T029) and the rail wiring (T046–T048). They are NOT used in Phase 2 Foundational implementations beyond declaration — the actual increment/reset logic lands with US5.
- [X] T011 Update `agent/agent.py` constants for Phase 2 data channel topics: keep the existing `CHECK_DATA_TOPIC = "voice-order.check"` and add `CART_DATA_TOPIC = "voice-order.cart"`. (The `voice-order.state` topic is conditional — added in T044 only if T003 found the participant-attributes path unreliable.)

**Checkpoint**: Cart entity exists, POS client accepts multi-item lists, `SocialCoffeeAgent` carries a cart, and the new prompt is loaded. The agent currently has NO cart tools registered — the Phase 1 `place_order(menu_item_name)` is the only tool until US1 lands. Do NOT start the demo at this checkpoint — it will not function until US1 replaces the tool surface.

---

## Phase 3: User Story 1 - Order multiple drinks in one check (Priority: P1) 🎯 MVP

**Goal**: Replace the single-item `place_order(name)` tool with the four-tool cart surface (`add_to_cart`, `get_cart`, `remove_from_cart`, `place_order`) and wire frontend cart-state events. After this phase the demo should pass quickstart Test 1 (composite multi-item utterance) and Test 4 (single POST at checkout).

**Independent Test**: Run `quickstart.md` Test 1 — say "Two lattes and an espresso, that's it" — and observe one POST `/checks` with two `menuItems` entries (Latte qty 2, Espresso qty 1), the agent speaking the real check number with item count 3, and the cart panel emptying. (The cart panel itself comes online in US3 — until then verify the data-channel topic is being published using LiveKit room logs or a debug hook.)

### Implementation for User Story 1

- [X] T012 [P] [US1] Implement the `add_to_cart` function-tool method on `SocialCoffeeAgent` in `agent/agent.py` per `contracts/add_to_cart.tool.md`. Decorator `@function_tool(name="add_to_cart", description=...)` with the description text from the contract. Behavior: call `menu.find_item(menu_item_name)`; if `None` return `{"error": "Item not on menu"}`. Validate `1 <= quantity <= 5`; on violation return `{"error": "Quantity must be 1-5 per call. For larger amounts, split into multiple calls."}`. Try `self._cart.add(canonical_name, quantity)`; catch `CartCapError` and return `{"error": "Cart cap reached. Maximum 10 items total. Currently <N> in cart; adding <quantity> would exceed the cap."}` (with `<N>` = current total). On success: publish cart event (T015 helper), return `{"cart": <self._cart.to_json()["items"]>, "total_quantity": self._cart.total_quantity()}`. Depends on T009.
- [X] T013 [P] [US1] Implement the `get_cart` function-tool method on `SocialCoffeeAgent` in `agent/agent.py` per `contracts/get_cart.tool.md`. No parameters. Returns `{"cart": ..., "total_quantity": ...}` from `self._cart.to_json()`. Does NOT publish a cart event (informational only). Does NOT mutate state. Always succeeds. Depends on T009.
- [X] T014 [P] [US1] Implement the `remove_from_cart` function-tool method on `SocialCoffeeAgent` in `agent/agent.py` per `contracts/remove_from_cart.tool.md`. Parameters: `menu_item_name: str`, `quantity: Optional[int] = None`. Off-menu → `{"error": "Item not on menu"}`. Not in cart → `{"error": "Item not in cart"}`. `quantity` provided and `< 1` → `{"error": "Quantity must be a positive integer."}`. Try `self._cart.remove(canonical_name, quantity)`; catch `CartQuantityError` for over-quantity and return `{"error": "Cannot remove <quantity>; only <current> in cart."}`. On success: publish cart event, return updated cart shape. Depends on T009.
- [X] T015 [US1] Add a private helper method `_publish_cart(self) -> None` on `SocialCoffeeAgent` in `agent/agent.py` that calls `self._ctx.room.local_participant.publish_data(json.dumps(self._cart.to_json(), separators=(",", ":")), reliable=True, topic=CART_DATA_TOPIC)`. Used by T012, T014, and T016 after each cart mutation. Depends on T009, T011.
- [X] T016 [US1] Replace the existing single-item `place_order` function-tool method on `SocialCoffeeAgent` in `agent/agent.py` with the cart-based version per `contracts/place_order.tool.md`. New signature has NO parameters. Behavior: if `self._cart.is_empty()` return `{"error": "Cart is empty"}` without contacting POS. Otherwise: build `items = [(menu.find_item(name)["menu_item_id"], qty) for name, qty in self._cart.to_payload_items()]`. Capture `pre_clear_total = self._cart.total_quantity()`. Call `pos_client.create_check(items)`. On `PosRequestError` → return `{"error": "POS request failed"}` (cart preserved). On success: clear cart (`self._cart._items.clear()`), call `_publish_cart()` (cart now empty), then publish the check payload `{"check_number", "item_count": pre_clear_total, "status": "open"}` on `CHECK_DATA_TOPIC` (publish order: cart-cleared first, then check, per research §R-4). Return `{"check_number": <int>, "item_count": pre_clear_total, "status": "open"}` to the LLM. Depends on T007, T009, T015.
- [X] T017 [US1] Update the `function_tools_executed` event handler in `agent/agent.py`:`entrypoint` to handle ALL four tools (not just `place_order`). Iterate `event.zipped()`; for each `output` whose `name` is `place_order`, preserve the existing Phase 1 behavior — `_tool_output_has_check_number` → set `close_on_next_reply = True` and `close_reason = "order complete"`, cancel silence timer; `_tool_output_has_error` → increment `pos_failure_count` and if `>= 2` set `close_on_next_reply = True` with reason `"POS failure retry exhausted"`. The new `add_to_cart`, `get_cart`, `remove_from_cart` outputs do NOT trigger session-close logic — they are pure cart shaping. (No-progress counter wiring lands in US5.) Depends on T012–T016.
- [ ] T018 [US1] Verify Phase 2 quickstart Test 1 passes against the local stack: "Two lattes and an espresso, that's it" → one `POST /checks` with two `menuItems` (Latte qty 2, Espresso qty 1) → spoken confirmation "Your order is in. Your check number is N. That's 3 items. Thank you." Check the agent log for the line confirming `item_count=3` (added in T006). The cart panel won't render yet (US3); verify cart-event publishing using a temporary log line or LiveKit room data-channel inspection.
- [ ] T019 [US1] Verify quickstart Test 2 (`get_cart` read-back) and Test 4 (single POST at checkout via "that's it") pass. Inspect agent logs to confirm exactly one `pos /checks` line per checkout — never more.
- [ ] T020 [US1] Verify quickstart Test 3 (`remove_from_cart` clear and decrement forms) passes. Inspect tool args in logs to confirm clear path uses no `quantity` and decrement path uses `quantity=1` or `quantity=2`.
- [ ] T021 [US1] Verify quickstart Test 8 (checkout failure preserves cart across retry) passes. Use the firewall-block / fake-POS-host trick documented in the test. Confirm the cart panel data-channel events show preservation: failure → no cart event; retry success → empty-cart event followed by check event.

**Checkpoint**: User Story 1 fully delivers a working multi-item voice loop with cart-mediated tools, single-POST checkouts, and preserved-cart failure paths. The frontend visual layer is still Phase 1's; that lands in US3.

---

## Phase 4: User Story 2 - Use quantities naturally up to 5 per item (Priority: P1)

**Goal**: The system prompt teaches the LLM to infer quantities from natural English ("two lattes", "three iced americanos") and to confirm-or-split when the user names a quantity > 5. The underlying tool already enforces `quantity ∈ [1, 5]` per call (see Phase 2 Foundational T004); this phase ensures the LLM uses it correctly.

**Independent Test**: Run quickstart Test 6 — say "Ten lattes" — and verify the agent confirms or splits rather than calling `add_to_cart` with `quantity=10`.

### Implementation for User Story 2

- [X] T022 [US2] Confirm the prompt loaded by T008 already contains rules 3 and 4 (BUILDING THE CART and QUANTITY RULES). If T008 was completed verbatim per the plan, this task is a verification only — read the rendered system prompt at agent startup (log it once at INFO level if not already, or temporarily print it from `SocialCoffeeAgent.__init__`) and confirm the >5-confirmation rule is present, including the exact recommended phrasing "Did you say ten lattes? I can add up to five at a time — would you like me to split that?". File: `agent/agent.py` (no edit if already in place).
- [ ] T023 [US2] Verify quickstart Test 6 (qty > 5 confirmation) passes. The agent must NOT call `add_to_cart` with `quantity=10`; it must ask the user. After the user confirms, the agent must issue two `add_to_cart(name, 5)` calls (or stop at the 10-cart-cap if applicable). Inspect tool-call logs in the agent.
- [ ] T024 [US2] Verify quickstart Test 7 (cart cap of 10) passes. Cart hits 10 → next `add_to_cart` returns `CartCapError`-derived error → agent gracefully steers to checkout without fabricating an addition. Inspect `function_tools_executed` log lines for the structured error path.

**Checkpoint**: User Story 2 fully delivers natural quantity inference up to 5/call and 10/cart, with the >5 confirmation behavior. P1 priority is fully complete after this phase.

---

## Phase 5: User Story 3 - See cart and order state on screen while talking (Priority: P2)

**Goal**: Frontend updates — live cart panel, four-state visual indicator (idle / listening / thinking / speaking), prominent post-checkout check number, "New Order" reset button. After this phase the demo is presentable.

**Independent Test**: Run a multi-item order while watching the screen. Cart panel updates within ~1 second of each `add_to_cart` / `remove_from_cart`. State indicator visibly changes between the four states during a normal exchange. Post-checkout, the check number is the largest visual element and "New Order" returns the page to idle.

### Implementation for User Story 3

- [X] T025 [P] [US3] Modify `web/index.html` to add three DOM regions inside the main view:
  - `<aside id="cartPanel" data-state="empty"><h2>Cart</h2><ul id="cartList"></ul><p id="cartTotal">0 items</p></aside>` for the cart panel.
  - `<div id="stateIndicator" data-state="idle"></div>` for the four-state visual indicator (replaces or augments the existing `#statusPill`).
  - `<button id="newOrderButton" hidden>New Order</button>` placed near the existing `#checkNumber` element. Hidden until checkout success.
  - Layout the cart panel as a right-column region on desktop; the existing transcript stays in its current position.
- [X] T026 [P] [US3] Modify `web/styles.css` to add the four state visuals on `#stateIndicator`:
  - `[data-state="idle"]` — neutral dot, no animation.
  - `[data-state="listening"]` — animated mic glyph (CSS keyframes, e.g. pulsing border or animated waveform around a mic SVG).
  - `[data-state="thinking"]` — spinner (CSS keyframes rotation).
  - `[data-state="speaking"]` — pulse or waveform animation.
  Add cart-panel layout: fixed right column at desktop widths, plain stacked rows below transcript on narrower viewports (out of scope for hard mobile support per FR-506; keep it readable on a laptop). Cart row template: `<li class="cart-row"><span class="cart-row-name">{name}</span><span class="cart-row-qty">× {qty}</span></li>`. Make the post-checkout `#checkNumber` element visually prominent (large font, contrasting color) — it should be the largest thing on the page after a successful order (FR-305).
- [X] T027 [US3] Modify `web/app.js` to add a `renderCart(items, totalQuantity)` function that rebuilds `#cartList` from the items array and updates `#cartTotal` to `"<n> item"` for n=1 or `"<n> items"` for n!=1. The function MUST treat each input as a full snapshot (not a delta), clearing and rebuilding the list. Wire it into `RoomEvent.DataReceived`: when `topic === "voice-order.cart"`, parse the JSON payload and call `renderCart(data.items, data.total_quantity)`. Depends on T025.
- [X] T028 [US3] Modify `web/app.js`:`handleData` (and the `RoomEvent.DataReceived` switch) to read the new `item_count` field from the `voice-order.check` payload. Update `renderCheckConfirmation(checkNumber, itemCount)`: display `"Order placed — check #<N>, <n> item(s)"` near the prominent `#checkNumber`. Show `#newOrderButton`. Set `setStatus("done")`. Depends on T025.
- [X] T029 [US3] Modify `web/app.js` to add the agent-state mapper. Implement `setStatusFromAttribute(state)` mapping `"initializing"|null|undefined → "idle"`, `"listening" → "listening"`, `"thinking" → "thinking"`, `"speaking" → "speaking"`, anything else → `"idle"`. Set `#stateIndicator[data-state]` accordingly. Wire two signal sources (per research §R-1):
  - **Primary**: `RoomEvent.ParticipantAttributesChanged` — when the agent participant's attributes change and `"lk.agent.state"` is in the changed set, call `setStatusFromAttribute(participant.attributes["lk.agent.state"])`.
  - **Fallback** (only if T003 found the attribute path unreliable): `RoomEvent.DataReceived` topic `"voice-order.state"` → call `setStatusFromAttribute(data.state)`.
  Both handlers are idempotent — duplicate signals are no-ops. Replace the Phase 1 heuristic in `RoomEvent.ActiveSpeakersChanged` (the one that toggles between `listening` and `speaking`) with this attribute-driven path; keep the `done` state branch from T028 intact.
- [X] T030 [US3] Modify `web/app.js` to add the `#newOrderButton` click handler:
  - Hide `#newOrderButton`.
  - Clear `#cartList` and reset `#cartTotal` to `"0 items"`.
  - Reset `#checkNumber` and the confirmation text to their initial empty state.
  - Call `room.disconnect()`.
  - Re-enable `#startButton` ("Start Order") so a fresh click spins up a new session with a fresh cart.
  Depends on T025.
- [X] T031 [US3] (Conditional, depends on T003 outcome) Skipped per T003: pinned LiveKit JS v2 exposes `RoomEvent.ParticipantAttributesChanged`, so the participant-attributes path remains the primary state signal. The frontend still accepts `voice-order.state` as a fallback topic.
- [ ] T032 [US3] Verify quickstart Test 1 visually: the cart panel updates as items are added; cart row format reads "Latte × 2" and "Espresso × 1"; total reads "3 items"; on checkout, the cart empties first, then the check number renders large, then the "New Order" button appears.
- [ ] T033 [US3] Verify state-indicator transitions during a normal exchange: idle (before Start Order) → listening (after greeting playout) → thinking (after user finishes speaking, during STT/LLM/tool span — covers the whole "agent working" interval per Clarifications Q3) → speaking (during agent TTS playout) → listening (back to user). Each transition appears within the 200 ms target of SC-207 in most observations.
- [ ] T034 [US3] Verify the "New Order" reset path: complete an order, click "New Order", confirm cart panel is empty, check display is cleared, status is `idle`, `#startButton` is enabled. Click Start Order — a new session begins with a fresh cart.

**Checkpoint**: User Story 3 fully delivers the visual layer. The demo is now presentable. P1 + P2 priorities complete.

---

## Phase 6: User Story 4 - Interrupt the agent mid-sentence (Priority: P3)

**Goal**: Confirm LiveKit Agents' default barge-in handles voice interruption for normal LLM-generated speech turns; the greeting and goodbye remain non-interruptible (Phase 1 behavior). In-flight tool calls survive an interruption (FR-403). No custom barge-in code is needed (research §R-2).

**Independent Test**: Run quickstart Test 5 — say a 5-item order, interrupt the agent mid-confirmation with "remove the cappuccino", verify the agent stops within ~300 ms and processes the new utterance.

### Implementation for User Story 4

- [X] T035 [P] [US4] Audit `agent/agent.py` for `allow_interruptions` settings on every `session.say` and `session.generate_reply` call site. Verify:
  - Greeting (`session.say(GREETING, ...)` near the end of `entrypoint`) keeps `allow_interruptions=False` — Phase 1 behavior preserved.
  - Goodbye (`session.say(GOODBYE, ...)` inside `silence_timeout` and inside the `_close_after_playout` paths) keeps `allow_interruptions=False`.
  - Silence reprompt (`session.say(SILENCE_REPROMPT, ...)`) keeps `allow_interruptions=True` — Phase 1 behavior preserved.
  - All other LLM-generated speech (the framework-driven `generate_reply` calls) uses the framework default of `allow_interruptions=True` — i.e., we do NOT pass `allow_interruptions=False` anywhere in the new Phase 2 paths.
  No code change expected unless an audit finding emerges.
- [ ] T036 [US4] Verify quickstart Test 5 passes: agent's audio cuts off within ~300 ms of detected user speech (best-effort; depends on Silero VAD characteristics); state transitions to `listening` (visible via T029); agent processes the new utterance against the post-tool-call cart state. Verify FR-403 specifically: the items added by `add_to_cart` calls in flight at interruption time DO appear in the cart afterward — the framework does not cancel tool calls.

**Checkpoint**: User Story 4 verified. No new code beyond audit; barge-in is delivered by inheriting framework defaults.

---

## Phase 7: User Story 5 - Session safety rails: re-prompt and item cap (Priority: P3)

**Goal**: Implement the no-progress turn counter (FR-209 / FR-210) — re-prompt the user back to ordering after 4 consecutive non-progressing user turns. The cart cap (FR-208) is already enforced by `Cart.add` in Phase 2 Foundational; this phase delivers only the no-progress nudge.

**Independent Test**: Run quickstart Test 10 — chat off-topic for 4 consecutive turns, observe the agent inject the steering nudge on the 5th turn's response.

### Implementation for User Story 5

- [X] T037 [P] [US5] Modify `agent/agent.py`:`entrypoint`'s `function_tools_executed` event handler (already updated in T017) to also reset the no-progress rail. After the existing `place_order` branches, add: for each executed tool whose `name` is in `PROGRESSING_TOOLS` (defined in T010), set `progressing_tool_fired_this_turn = True`. After the loop, if any progressing tool fired in this batch, also set `no_progress_turn_count = 0` and `no_progress_reprompt_armed = True`. Depends on T017.
- [X] T038 [US5] Modify `agent/agent.py`:`entrypoint`'s `user_input_transcribed` event handler to reset the per-turn flag at the start of each new user turn: when `event.is_final` and the transcript is non-empty, set `progressing_tool_fired_this_turn = False`. (The existing `silence_reprompted = False` reset and `cancel_silence_timer()` call stay.) Depends on T010.
- [X] T039 [US5] Modify `agent/agent.py`:`entrypoint`'s `agent_state_changed` event handler to increment the no-progress counter on the `speaking → listening` transition. Capture `previous_state` from the existing handler signature (LiveKit Agents' `AgentStateChangedEvent` exposes both `old_state` and `new_state`; use whichever the framework provides). When `previous_state == "speaking"` and `new_state == "listening"`, if `progressing_tool_fired_this_turn is False` then `no_progress_turn_count += 1`. The existing silence-timer arm/cancel branches stay. Depends on T010.
- [X] T040 [US5] Modify `agent/agent.py`:`entrypoint`'s `user_input_transcribed` event handler — extend the same handler edited in T038. After resetting `progressing_tool_fired_this_turn`, check the rail trigger: if `no_progress_turn_count >= 4` and `no_progress_reprompt_armed`, schedule a one-shot per-turn instruction injection. Implementation: `asyncio.create_task(_inject_no_progress_reprompt(session))` where `_inject_no_progress_reprompt` calls `await session.generate_reply(instructions="The user has gone several turns without ordering. Briefly steer them back: ask 'Would you like to order something from the menu?' Do not refuse to chat — just gently redirect.")`. Set `no_progress_reprompt_armed = False`. Define `_inject_no_progress_reprompt` as a small inner coroutine inside `entrypoint`. The flag re-arms in T037 when a progressing tool fires.

  *Fallback per research §R-3*: if `session.generate_reply(instructions=...)` is unavailable in the pinned `livekit-agents` version, instead append a one-shot system-role message to the agent's chat context for the next turn (LiveKit Agents v1.x exposes `agent.chat_ctx.add_message(role="system", content=...)` or equivalent). Keep the same wording. Test 10 must pass either way.

- [ ] T041 [US5] Verify quickstart Test 10 passes: chat off-topic for 4 consecutive user turns, then on the 5th user turn confirm the agent's reply contains the steering nudge ("Would you like to order something from the menu?" or equivalent). Then order something and verify the rail resets — chat off-topic again for 4 turns and the nudge fires a second time only after the post-order re-arm.
- [ ] T042 [US5] Verify quickstart Test 7 (cart cap) still passes after US5 wiring (the rail wiring should be orthogonal to the cap; this is a regression check).

**Checkpoint**: All five user stories delivered. P3 priority complete.

---

## Phase 8: Polish & Cross-Cutting Concerns

**Purpose**: Final pass — README updates, full quickstart run, code cleanup.

- [X] T043 [P] Update top-level `README.md` to describe Phase 2: append the manual test scripts from `specs/002-multi-item-voice-order/quickstart.md` (Tests 1–10) under a new "Phase 2 manual tests" heading. Cross-link to the spec, plan, and quickstart.
- [ ] T044 Run all 10 tests in `specs/002-multi-item-voice-order/quickstart.md` against the local stack and record pass/fail for each. Hard failures must be fixed before the phase is considered complete; soft findings (verbosity, wording variants within the prompt's allowed range) can ship as annotated notes in this task.
- [X] T045 [P] Cleanup: remove any temporary debug logs added during T018–T021 (e.g., the cart-event publish log line if it duplicates information already in `function_tools_executed`). Confirm `agent/agent.py` and `agent/cart.py` have no unused imports, no orphan helpers, and no commented-out Phase 1 single-item code paths (`place_order(menu_item_name)` is fully replaced — Phase 1 contract is now historical per `contracts/place_order.tool.md` § "Replaces").
- [X] T046 [P] Constitutional cross-check pass: re-read `.specify/memory/constitution.md` and audit `agent/`, `web/`, and the data channel against principles I (single responsibility), III (tool-call = only path to order — cart-shaping tools are POS-free; only `place_order` calls `pos_client.create_check`), IV (single source of truth for menu — cart tools resolve canonical names through `menu.find_item`; `Cart` itself has no `menu` import), VI (idempotency — `_post_check` generates a fresh UUID per POST and the 401 retry re-enters `_post_check`), IX (≤3 modules — `agent/cart.py` is a sibling file inside the existing agent module, not a fourth top-level concern), and XII (honesty about scope — prompt still uses "Your order is in. Your check number is [N]. That's [count] [items|item]. Thank you." and never claims payment). No failing principles found.
- [ ] T047 (Optional, do only if explicitly requested) Add unit-style tests for `agent/cart.py` covering Cart.add merge, Cart.remove decrement-vs-clear, cap enforcement, and to_json shape. Constitution allows tests but forbids POS mocks that hide real failure modes — these tests touch only the pure `Cart` class, so no POS mocks are involved. Place under `tests/unit/test_cart.py`. Defer if not requested.

**Checkpoint**: Phase 2 ready for demo.

---

## Dependencies & Execution Order

### Phase Dependencies

- **Phase 1 (Setup)**: T001 must succeed (Phase 1 baseline healthy); T002 and T003 are independent.
- **Phase 2 (Foundational)**: depends on Phase 1.
  - T004 and T005 are independent (different files); can run in parallel.
  - T006 depends on T005 (same file, sequential).
  - T007 depends on T005 and T006.
  - T008 modifies the system prompt constant, independent of T004–T007.
  - T009 depends on T004 (imports `Cart`).
  - T010 modifies `agent/agent.py` closure state, must follow T008/T009 (same file).
  - T011 modifies `agent/agent.py` constants — co-locate with T008 if possible, but independent of T009/T010.
  - **All Phase 2 tasks must complete before any user-story phase begins.**
- **Phase 3 (US1)**: depends on Phase 2 complete.
  - T012, T013, T014 are conceptually parallel (separate methods on the same class) but live in the same file `agent/agent.py` — sequence them T012 → T013 → T014 to avoid merge conflicts in a single-developer flow. With multiple developers / branches, can parallelize.
  - T015 (publish helper) depends on T009 + T011 only; can land before T012–T014.
  - T016 (place_order rewrite) depends on T007, T009, T015.
  - T017 (function_tools_executed handler) depends on T012–T016.
  - T018–T021 are verification tasks, depend on T012–T017.
- **Phase 4 (US2)**: depends on Phase 3.
  - Mostly verification of prompt rules already loaded by T008.
- **Phase 5 (US3)**: depends on Phase 3 (frontend needs the cart and check events from US1 to flow). Inside Phase 5:
  - T025, T026 are different files — can run in parallel.
  - T027–T030 all modify `web/app.js`; sequence them.
  - T031 only fires if T003 found the attribute path unreliable.
- **Phase 6 (US4)**: depends on Phase 3 + Phase 5 (interruption is observable via the visual state change implemented in US3).
- **Phase 7 (US5)**: depends on Phase 3 (needs the four cart tools). Independent of US3 / US4.
- **Phase 8 (Polish)**: depends on all desired user stories complete. T044 depends on US3 for visual checks and US5 for rail behavior.

### Within Each User Story

- The four cart-tool methods are independent code surfaces — they can be drafted in parallel and then integrated.
- Frontend tasks (US3) split cleanly: HTML / CSS / JS — three contributors can work in parallel after T025 lands the DOM ids.

### Parallel Opportunities

- T004 and T005 (Foundational, different files).
- T025 and T026 (US3, different files: HTML and CSS).
- T035 (US4 audit) and T037–T040 (US5 implementation) — different concerns, different code regions.
- All `[P]` tasks across phases that share no file dependencies can be scheduled in parallel by separate developers.

---

## Parallel Example: User Story 1

```bash
# After Phase 2 Foundational completes, with multiple developers:
Developer A: T012 — Implement add_to_cart in agent/agent.py
Developer B: T013 — Implement get_cart in agent/agent.py
Developer C: T014 — Implement remove_from_cart in agent/agent.py
# All three converge on the same file but on disjoint methods —
# coordinate via short-lived branches or pair-merge.

# After T012–T015 land:
Developer A: T016 — Replace place_order with cart-based version
Developer B: T017 — Update function_tools_executed handler
```

## Parallel Example: User Story 3

```bash
Developer A: T025 — Add cart panel + state indicator + New Order DOM in web/index.html
Developer B: T026 — Add four-state visuals + cart layout in web/styles.css
Developer C: (waits for T025) T027 — Add renderCart in web/app.js
```

---

## Implementation Strategy

### MVP First (User Story 1 Only)

1. Phase 1: Setup — verify Phase 1 baseline.
2. Phase 2: Foundational — Cart entity + multi-item POS client + prompt rewrite + cart-attribute scaffolding.
3. Phase 3: User Story 1 — four cart tools wired, single POST at checkout, cart events published.
4. **STOP and VALIDATE**: run quickstart Tests 1, 2, 3, 4, 8 against the local stack. The frontend won't render the cart yet, but the voice loop is fully working.
5. Demo if time-pressured — the cart panel can be the next deliverable.

### Incremental Delivery

1. Foundation + US1 → Voice loop is multi-item and demo-able verbally (MVP).
2. Add US2 → Verify natural quantity inference works (mostly prompt verification).
3. Add US3 → Frontend is presentable: cart panel + state visuals + New Order. **Demo-grade.**
4. Add US4 → Barge-in audit. Likely no code change.
5. Add US5 → No-progress safety rail. Removes a demo failure mode (open mic with chatty user).
6. Polish (Phase 8) → README + full quickstart run.

### Parallel Team Strategy

With 2–3 developers:

1. Developer X: leads Phase 2 Foundational (T004 → T005 → T006 → T007 in `pos_client.py`; T008–T011 in `agent.py`).
2. Once Phase 2 is done:
   - Developer X: US1 (T012–T021) — backend cart tools.
   - Developer Y: US3 (T025–T034) — frontend, in parallel with US1 since the data-channel contract is already specified in `contracts/data_channel.md`.
   - Developer Z (if available): US5 (T037–T042) — no-progress rail; depends on US1's tool-execution event being live, so synchronizes with X around T017.
3. US2, US4 are mostly verification — fold into the verifying developer's work.
4. Phase 8 is shared.

---

## Notes

- `[P]` tasks = different files, no dependencies on incomplete tasks. Most cart-tool tasks within US1 share `agent/agent.py` so they are sequenced rather than parallelized when a single developer is implementing.
- `[Story]` label maps each task to a specific user story for traceability. Foundational, Setup, and Polish phases have no story label.
- Phase 2 is **manual-test-only** per Constitution and per user input. The optional unit tests (T047) are a polish-phase nice-to-have, not required.
- Verification tasks (T018–T021, T023–T024, T032–T034, T036, T041–T042) anchor each phase to a concrete pass/fail signal from `quickstart.md`. Treat them as part of the work, not as a separate QA pass.
- Constitutional cross-check (T046) is the final gate before merging — any failing principle requires an amendment to `.specify/memory/constitution.md`, NOT a silent override.
- Avoid: vague tasks, same-file conflicts during parallel work, cross-story dependencies that break the user-story-independence model.
