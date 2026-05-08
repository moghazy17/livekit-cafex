# Feature Specification: Multi-Item Voice Order (Phase 2)

**Feature Branch**: `002-multi-item-voice-order`
**Created**: 2026-05-08
**Status**: Draft
**Input**: User description: "Phase 2 builds on the Phase 1 single-item voice ordering loop (see `specs/001-voice-drink-order/spec.md`). Phase 2 adds multi-item carts with quantities, an improved frontend (live cart, visual states, post-checkout check display), barge-in, and session safety rails — keeping the same fixed 12-item drink menu, the same Simphony POS contract, and the same out-of-scope rules around modifiers, payment, food, and persistence."

## Relationship to Phase 1

Phase 2 is **additive**. Everything in `specs/001-voice-drink-order/spec.md` continues to hold unless overridden here:

- The 12-item drink menu, canonical names, aliases, and `menuItemId` mapping are unchanged (Phase 1 FR-009 through FR-014).
- Out-of-scope-modifier silent-stripping rules (size, milk type, sugar level, decaf, "extra hot", etc.) are unchanged (Phase 1 FR-016 / FR-016a).
- POS auth, startup token fetch, env-var contract, and 401 transparent-refresh path are unchanged (Phase 1 FR-026 through FR-029). Each `/checks` call still uses a freshly generated idempotency identifier.
- The "never fabricate a check number" rule is unchanged (Phase 1 FR-021, SC-008).
- English-only is unchanged (Phase 1 FR-008).

Phase 2 changes the **shape of an order** (one check can carry multiple line items with quantities), the **agent's tool surface** (cart-management tools instead of a one-shot `place_order(name)`), and the **frontend** (cart panel, visual states, New Order reset). The single-item happy-path wording from Phase 1 FR-023 is replaced by the multi-item wording in FR-206 below.

## Clarifications

### Session 2026-05-08

- Q: Should the `remove_from_cart` tool support decrement directly, or stay clear-only and let the LLM orchestrate decrement via clear-then-re-add? → A: Add an optional `quantity` parameter. Signature becomes `remove_from_cart(menu_item_name: str, quantity: Optional[int] = None)` — when `quantity` is omitted, the entry is cleared entirely; when provided, the entry's quantity is decremented by that amount (and the entry is removed if it reaches 0). One tool call covers both "remove a latte" (`quantity=1`) and "remove the lattes" (`quantity` omitted). The tool surface stays at 4 tools.
- Q: How should Phase 2 reconcile the original "90-second hard timeout on no user speech" from the user input with Phase 1's existing silence handling (7s no-speech re-prompt → another 7s → end at ~14s)? → A: Keep Phase 1's silence handling verbatim — 7s re-prompt, 14s end — and drop the proposed Phase 2 90-second rail as redundant. Phase 2 does NOT introduce a new idle timeout; FR-211 is removed. The "90 seconds" in the user input was a misestimate of the existing Phase 1 budget. Net effect: Phase 2 has only two new safety rails — the no-progress re-prompt (FR-209/FR-210) and the cart-quantity cap (FR-208). Idle silence is fully governed by Phase 1 FR-008a.
- Q: When does the `thinking` visual state fire — only during LLM inference, only during tool calls, or every "agent is working" span? → A: Whole-span mapping. `thinking` covers the entire interval from end-of-user-utterance to start-of-agent-speech, encompassing STT, LLM inference, and tool calls (including `place_order`'s POS round-trip of up to 5 seconds). No distinct `placing-order` state is added. This keeps the four-state model in FR-303 and produces a visible spinner whenever the agent is doing work — which is the most useful demo signal regardless of whether the work is local or hitting Simphony.

## User Scenarios & Testing *(mandatory)*

### User Story 1 — Order multiple drinks in one check (Priority: P1)

A walk-up customer wants more than one drink. They speak the order naturally — either as one long utterance ("two lattes and an espresso") or built up over several turns ("can I get a cappuccino… and an iced latte… actually make that two iced lattes"). The agent maintains a running cart, confirms additions briefly, can read the cart back on request, and only contacts the POS at explicit checkout. The customer hears one check number for the whole order.

**Why this priority**: This is the headline Phase 2 capability. Without multi-item ordering, Phase 2 has no reason to exist on top of Phase 1.

**Independent Test**: Join a fresh session, say "I'd like a cappuccino and two lattes", optionally ask "what's in my order?", then say "that's it". Verify (a) the agent reads back exactly cappuccino × 1 and latte × 2, (b) one POS check is opened with two line items (`Cappuccino` qty 1, `Latte` qty 2), (c) the agent speaks the real `checkNumber` along with an item count of 3, (d) the same `checkNumber` is shown on screen.

**Acceptance Scenarios**:

1. **Given** a fresh session, **When** the user says "I'll have a latte and an espresso", **Then** the agent adds Latte × 1 and Espresso × 1 to the cart, confirms briefly (e.g. "Added a latte and an espresso. Anything else?"), and does NOT contact the POS yet.
2. **Given** a cart containing Latte × 1, **When** the user says "actually, make it two lattes", **Then** the cart shows Latte × 2 (one merged entry, not two separate ones) and the agent confirms the change.
3. **Given** a cart containing Cappuccino × 1 and Iced Latte × 2, **When** the user says "what do I have so far?" (or "what's in my order?", "read me the cart", "what did I order?"), **Then** the agent reads the cart back from the actual session state — listing each item with its quantity — and does not invent or omit items.
4. **Given** a non-empty cart, **When** the user says any of the explicit checkout phrases ("that's it", "that's all", "checkout", "done", "place the order", "I'm finished", "that's everything"), **Then** the agent calls `place_order` exactly once, the POS receives one `/checks` POST with all cart items in the `menuItems` array (each with its `quantity` field), and the agent speaks back the real check number plus the total item count: "Your order is in. Your check number is [N]. That's [count] items. Thank you."
5. **Given** a single-item cart (e.g. Latte × 1) at checkout, **When** the agent confirms, **Then** the wording uses the singular form: "That's 1 item. Thank you." (or the canonical Phase 1 form "That's one Latte. Thank you." — either is acceptable; see FR-206).
6. **Given** the agent has just confirmed a successful checkout, **When** the page renders the confirmation, **Then** a "New Order" button is visible alongside the prominent check number; pressing it resets the page to the idle state, clears any displayed cart, and is ready to start a fresh session.
7. **Given** the user names something off-menu mid-cart (e.g. "and a hot chocolate"), **When** the agent processes the utterance, **Then** the off-menu item is NOT added to the cart, the agent says it isn't available and suggests the closest on-menu drink (Phase 1 FR-015 behavior), and existing cart contents are preserved.

---

### User Story 2 — Use quantities naturally up to 5 per item (Priority: P1)

A customer says "three espressos" instead of repeating "espresso, espresso, espresso". The agent infers the quantity from natural-number words (one through five) or digits ("3 espressos"), and packs them as a single line item with a `quantity` field. If the spoken number exceeds 5 for one item, the agent does not silently accept it — it confirms or asks the customer to split the order — to guard against STT mishearing ("twelve" misheard from "two", etc.).

**Why this priority**: Multi-item ordering without quantity is unnatural for groups (the common demo scenario). This is in the same priority tier as Story 1.

**Independent Test**: In a fresh session, say "three espressos and two cappuccinos, that's it". Verify the cart and the POS check both show Espresso qty 3 and Cappuccino qty 2 as two line items (not five), and the agent confirms "5 items" at checkout.

**Acceptance Scenarios**:

1. **Given** a fresh session, **When** the user says "two lattes", **Then** the cart contains exactly one entry — Latte × 2 — and the POS payload at checkout will send a single `menuItems` element with `quantity: 2` (NOT two separate elements with quantity 1).
2. **Given** a fresh session, **When** the user says "three iced americanos", **Then** the cart contains Iced Americano × 3 as one entry.
3. **Given** the user says a number greater than 5 for a single item (e.g. "ten lattes", "seven espressos"), **When** the agent processes the utterance, **Then** the agent does NOT add the item silently. The agent asks the user to confirm or split the order — for example "Did you say ten lattes? I can add up to five at a time — would you like me to split that?" — and only adds to the cart after the user explicitly confirms a number ≤ 5 or splits the request.
4. **Given** the user said no number ("a latte", "I'll have an iced americano"), **When** the agent calls `add_to_cart`, **Then** the quantity defaults to 1.
5. **Given** the user says "one of each kind of latte" or any phrasing that does not name a specific number per item, **When** the agent processes it, **Then** the agent asks for clarification rather than guessing quantities.

---

### User Story 3 — See cart and order state on screen while talking (Priority: P2)

The customer can glance at the screen and see exactly what the agent has heard them order, plus what state the agent is in (listening, thinking, speaking). After checkout, the screen prominently shows the final check number and a clear "New Order" button.

**Why this priority**: This is the difference between a working voice loop and a *demo-able* voice loop. Without it, observers can't tell what the agent has captured. P2 because the underlying voice loop in Stories 1 and 2 still works without the visual cart — but Phase 2's value as a presentable demo depends on this.

**Independent Test**: Watch the screen while ordering. Verify (a) each item the agent hears appears in a live cart panel with its quantity, (b) the visual state changes between idle, listening (animated mic), thinking (spinner), and speaking (waveform/pulse), and (c) on checkout, the check number is the most prominent element on the page, with a "New Order" button next to it.

**Acceptance Scenarios**:

1. **Given** the user has just had Latte × 1 added to the cart by the agent, **When** the cart panel renders, **Then** the panel shows one row reading "Latte" and "× 1" within ≤ 1 second of the agent's confirmation.
2. **Given** the user adds Latte × 2, **When** the cart panel updates, **Then** the existing Latte row updates its quantity to "× 2" (not a duplicate row).
3. **Given** the agent state changes from listening → thinking → speaking → listening, **When** each state transition occurs, **Then** the on-screen state indicator updates within ≤ 200 ms of the underlying state change, with the documented visuals: animated mic for listening, spinner for thinking, waveform or pulse for speaking, neutral for idle.
4. **Given** a successful checkout, **When** the agent's confirmation finishes, **Then** the page displays the check number as the largest visual element, the line "Order placed — check #[N], [count] items", and a "New Order" button.
5. **Given** a successful checkout was just shown, **When** the user clicks "New Order", **Then** the page resets to idle, the cart panel is empty, the previous check number is cleared from view, and the user can start a fresh session by clicking "Start Order" again.

---

### User Story 4 — Interrupt the agent mid-sentence (Priority: P3)

While the agent is speaking ("Anything else for you today? We have…"), the customer talks over it ("yeah, an espresso"). The agent stops speaking immediately and listens — it doesn't talk over the customer or finish its sentence first.

**Why this priority**: Real conversation requires this; without it the demo feels robotic. P3 because Stories 1–3 still produce a complete order without it.

**Independent Test**: Say "I'd like a latte" and wait for the agent to start speaking its long confirmation. Halfway through, say "and an espresso". Verify the agent's audio stops within ~300 ms of the user's voice being detected, and the agent processes the new utterance.

**Acceptance Scenarios**:

1. **Given** the agent is speaking, **When** the user begins speaking detectably, **Then** the agent's spoken audio stops within ~300 ms and the visual state transitions to listening.
2. **Given** the agent's speech was interrupted, **When** the user finishes their utterance, **Then** the agent processes the new utterance against the current cart state — it does NOT replay or finish the interrupted sentence.
3. **Given** the agent had a tool call in flight when interrupted (e.g. `add_to_cart`), **When** the call completes after the interruption, **Then** the cart still reflects that tool call's result (the cart is not rolled back) and the agent's next response accounts for it.

---

### User Story 5 — Session safety rails: re-prompt, item cap (Priority: P3)

The session protects itself against two Phase 2-specific failure modes: an open mic with the user chatting but never ordering, and an oversized cart. Idle silence (a totally absent caller) is already handled by Phase 1's inherited 7s/14s silence rule.

**Why this priority**: Demo hygiene. None of these scenarios block the happy path; they protect the system from looking broken when the customer wanders off topic or asks for too much.

**Independent Test**:
- (a) Greet the agent, then chat without ordering ("how's the weather", etc.) for 5 turns. Verify the agent re-prompts on the 5th turn with an order-focused question.
- (b) Order quantities that sum to >10 ("five lattes and six espressos"). Verify the agent declines the addition that would exceed the cap and suggests checking out.
- (c) (Inherited from Phase 1, listed for completeness) Connect, then say nothing. Verify the agent re-prompts at ~7s and ends the session at ~14s per Phase 1 FR-008a.

**Acceptance Scenarios**:

1. **Given** the session has gone four consecutive user turns without any cart-modifying tool call (`add_to_cart`, `remove_from_cart`, `place_order`), **When** the user's fifth turn also fails to progress toward an order, **Then** the agent gently re-prompts: "Would you like to order something from the menu?" (or equivalent wording naming the menu category).
2. **Given** the cart total quantity is 8, **When** the user requests an addition that would push the total over 10 (e.g. "three more cappuccinos"), **Then** the agent does not add the over-cap items: it explains the cap, suggests checking out, and offers to add as many as still fit (in this case 2). The cart is never allowed to exceed 10.
3. **Given** the re-prompt fired and the user does respond with a valid order on the next turn, **When** the agent processes that turn, **Then** the re-prompt counter resets to 0 and ordinary cart flow resumes.
4. **Given** a Phase 1 silence-end has fired (14s no usable speech), **When** the session ends, **Then** any cart contents are discarded along with the session, consistent with FR-213.

---

### Edge Cases

- **Empty-cart checkout**: User says "checkout" or "that's all" with an empty cart. The agent does NOT call `place_order`; it asks "Your cart is empty — what would you like to order?" and stays listening.
- **Same item, same name, ordered twice in different turns**: "I'll have a latte" then later "another latte". The cart shows Latte × 2 (one entry, merged), not two Latte × 1 entries (FR-201).
- **Removing an item that isn't in the cart**: User says "remove the espresso" when no espresso is in the cart. The agent says it isn't in the cart and reads back what is.
- **Removing one of two**: User has Latte × 2 and says "remove a latte". The cart goes to Latte × 1 (decrement). User then says "remove the latte" or "remove the lattes" — cart goes to empty for that line item. Decrement-vs-clear semantics are defined in FR-204.
- **Quantity beyond 5 confirmed by the user**: After the agent asks, the user says "yes, ten lattes" — the agent splits into two `add_to_cart` calls of 5 each (FR-202b). The single-call ceiling of 5 is a tool-layer guard against STT mishearings; the user's explicit confirmation legitimizes the higher total.
- **Quantity beyond cap even after split**: User wants 12 lattes. The 10-item cart cap (FR-208) is the hard ceiling — the agent explains and adds 10 maximum, regardless of how the user phrased it.
- **Checkout failure (POS down) with a non-trivial cart**: The agent says the Phase 1 failure line ("I'm sorry, I couldn't reach the kitchen system. Please try again in a moment.") and KEEPS the cart intact. The user gets one retry attempt (Phase 1 FR-024a). If the retry succeeds, the same cart is sent and one check is opened. If the retry also fails, the session ends with a goodbye and the cart is discarded.
- **Barge-in during cart read-back**: User interrupts the agent mid-list ("…cappuccino, and one iced—") with "actually remove the iced latte". The agent stops, processes the removal, then can re-list on next request.
- **User says checkout phrase mid-sentence**: "I'll have a latte, that's it" — the agent should add the latte first, then proceed to checkout (do not skip the addition). Practically this means the agent issues `add_to_cart` then `place_order` in one turn. The POST to `/checks` still happens exactly once.
- **Interruption canceling a checkout in flight**: If the user interrupts AFTER `place_order` has been sent but before the response, the order has already gone through. The agent must speak the real `checkNumber` once received (it does not pretend the order didn't happen). Idempotency on the POS side is guaranteed by the per-call idempotency id (Phase 1 FR-019).
- **"New Order" pressed during an active session**: The button is only shown after a successful checkout (FR-306). A separate "End Session" button is available during an active session (Phase 1 FR-002).
- **Re-prompt counter and cart-only-questions**: Asking "what's in my order?" via `get_cart` is informational, not progress. It does NOT reset the no-progress counter. Only `add_to_cart`, `remove_from_cart`, or `place_order` reset the counter (FR-209).

## Requirements *(mandatory)*

> Phase 2 requirements are numbered in the **FR-2xx** range to avoid collision with Phase 1's FR-0xx series. Where Phase 2 supersedes a Phase 1 requirement, both numbers are noted.

### Cart and ordering (replaces Phase 1 FR-017 through FR-023)

- **FR-201**: The system MUST maintain a per-session cart. The cart is an ordered list of line entries; each entry has a canonical menu item name (one of the 12 in the Phase 1 menu) and an integer quantity ≥ 1. Two entries with the same canonical name MUST NOT coexist — adding the same item twice MUST merge into a single entry whose quantity is the sum.
- **FR-202**: The agent MUST infer quantity from English number words ("one"–"five"), digits ("1"–"5"), and the implicit default of 1 when no number is spoken. Inferred quantity per single `add_to_cart` call MUST be in `[1, 5]` inclusive.
- **FR-202a**: When the user names a quantity greater than 5 for a single item in one utterance, the agent MUST NOT call `add_to_cart` for that item silently. It MUST first ask the user to confirm or split, naming the 5-per-call ceiling (e.g. "Did you say ten lattes? I can add up to five at a time — would you like me to split that?").
- **FR-202b**: After the user explicitly confirms a quantity above 5, the agent MUST satisfy it via multiple `add_to_cart` calls of ≤ 5 each (e.g. 10 → two calls of 5). The total still MUST NOT cause the cart-wide cap (FR-208) to be exceeded.
- **FR-203**: When the user asks what they've ordered ("what do I have so far?", "what's in my order?", "read back my order", "what did I order?", or any equivalent phrasing), the agent MUST call `get_cart` and read back from its result. The agent MUST NOT recite the cart from prior conversational memory.
- **FR-204**: The agent MUST support removal via natural phrasing by calling `remove_from_cart` with the appropriate `quantity` argument. The interpretation is: "remove a latte" / "take off a latte" / "remove two lattes" → `remove_from_cart("Latte", quantity=N)` (decrement by N; entry removed if quantity reaches 0); "remove the latte" / "remove the lattes" / "delete latte" → `remove_from_cart("Latte")` with no `quantity` (entry cleared entirely). Removing an item not in the cart MUST result in the agent saying the item isn't in the cart (no error to the user) and the cart MUST be unchanged.
- **FR-205**: At explicit checkout, the agent MUST call `place_order` exactly once, which MUST POST exactly one `/checks` request to the POS containing every cart item in the `menuItems` array. Each `menuItems` element MUST set its `quantity` field to that line entry's quantity. The agent MUST NOT emit duplicate elements with quantity 1 to represent multiplicity.
- **FR-206**: On successful checkout, the agent MUST speak: "Your order is in. Your check number is [N]. That's [count] [items|item]. Thank you." where `[N]` is the real `checkNumber` returned by the POS, `[count]` is the sum of quantities across all cart entries, and the noun is "item" when count = 1 and "items" when count > 1. The agent MUST NOT speak per-item prices (Phase 1 FR-025 holds).
- **FR-207**: Explicit checkout phrases the agent MUST recognize include at minimum: "that's it", "that's all", "that's everything", "checkout", "place the order", "place my order", "done", "I'm done", "I'm finished", "ready to order", "submit". Any clearly equivalent phrasing should also work; ambiguous phrasings ("ok", "yes") MUST NOT trigger checkout on their own.
- **FR-207a**: If the user says a checkout phrase while the cart is empty, the agent MUST NOT call `place_order`. The agent MUST inform the user the cart is empty and re-prompt for an order.

### Cart cap and session-progress safety rails

- **FR-208**: The cart MUST never exceed a total summed quantity of 10. When an `add_to_cart` request would push the total above 10, the tool MUST reject the call (or the agent MUST partial-fill up to the cap), the agent MUST explain the cap, and the agent SHOULD suggest checking out with what's already in the cart.
- **FR-209**: The system MUST track a "no-progress turn counter" per session. The counter increments by 1 for each completed user turn that does NOT result in a call to `add_to_cart`, `remove_from_cart`, or `place_order`. Calls to `get_cart` are informational and do NOT reset the counter. Any successful call to `add_to_cart`, `remove_from_cart`, or `place_order` resets the counter to 0.
- **FR-210**: When the no-progress turn counter reaches 4, on the agent's next response the agent MUST insert one gentle order-focused re-prompt: "Would you like to order something from the menu?" (or equivalent). The re-prompt fires at most once per session unless `add_to_cart` / `remove_from_cart` / `place_order` is called between re-prompts (i.e., the rail re-arms only after real progress).
- **FR-211**: *(Removed.)* Phase 2 introduces no new idle-timeout rule; silence handling is fully inherited from Phase 1 FR-008a (7-second no-speech re-prompt → another 7 seconds → goodbye and end). On any Phase 1 silence-end, the cart is discarded with the session per FR-213. No `place_order` call is made on this path.

### Tool surface (replaces Phase 1's single `place_order(name)`)

- **FR-212**: The agent MUST be exposed exactly these four tools and no other order-related tools:
  - `add_to_cart(menu_item_name: str, quantity: int) -> Cart`. Validates that `menu_item_name` is one of the 12 canonical names, that `quantity` is in `[1, 5]`, and that the post-add cart total does not exceed 10. Merges with an existing entry of the same name. Returns the full updated cart `[{name, quantity}, ...]`. Returns a structured error object on validation failure.
  - `get_cart() -> Cart`. Returns the current session cart `[{name, quantity}, ...]`. Always succeeds; returns `[]` when the cart is empty.
  - `remove_from_cart(menu_item_name: str, quantity: Optional[int] = None) -> Cart`. When `quantity` is omitted (or `None`), removes the entire entry for that name. When `quantity` is provided, it MUST be a positive integer; the named entry's quantity is decremented by that amount, and the entry is removed entirely if it reaches 0. Validates that `menu_item_name` is one of the 12 canonical names and that the entry exists in the cart. Returns the updated cart, or a structured error if the item isn't present or `quantity` is non-positive or exceeds the current entry's quantity.
  - `place_order() -> { check_number: int, item_count: int, status: "open" }`. Sends one `/checks` POST with all current cart items. On success, clears the session cart and returns the result. On any failure (Phase 1 FR-021 conditions: non-2xx, network error, > 5 s response time, including the post-401-refresh path of Phase 1 FR-029), preserves the cart and returns a structured error to the LLM. Generates a fresh idempotency id per call (Phase 1 FR-019). MUST NOT be called with an empty cart — if it is, returns `{ error: "Cart is empty" }` without contacting the POS.
- **FR-213**: All four tools operate on the same per-session cart. There is no global or cross-session cart state. When the LiveKit session ends (timeout, user End Session, "New Order" reset, or after a successful checkout), the cart MUST be discarded.
- **FR-214**: The matching rules from Phase 1 FR-009 through FR-016a (canonical names, aliases, "latte" / "americano" no-qualifier defaults, "hot" / "iced" / "spanish" qualified items, modifier silent-stripping, off-menu refusal, ambiguity clarification) MUST apply on every `add_to_cart` call. The Phase 1 menu (12 items, listed in the Phase 1 spec Key Entities) is unchanged.

### Frontend (extends Phase 1 FR-001 through FR-005)

- **FR-301**: The page MUST render a live cart panel that lists each cart entry as one row showing the canonical name and the quantity (e.g. "Iced Latte × 2"). Updates MUST be reflected within ≤ 1 second of the corresponding `add_to_cart` / `remove_from_cart` / successful `place_order` call.
- **FR-302**: The cart panel MUST update an existing entry in place when its quantity changes — it MUST NOT render duplicate rows for the same canonical name.
- **FR-303**: The page MUST visually distinguish four agent states with the following visuals and firing rules:
  - `idle`: neutral indicator (no animation). Fires before the user starts the session and after the session ends.
  - `listening`: animated microphone glyph. Fires while the agent is actively capturing user audio (i.e., the user is speaking or the agent is awaiting the user's first audio after a turn boundary).
  - `thinking`: spinner. Fires during the entire span from the end of the user's utterance to the start of the agent's spoken response. This single state covers STT transcription, LLM inference, and any in-flight tool calls — including `place_order`'s POS round-trip (which may take up to 5 seconds per Phase 1 FR-021). No separate `placing-order` state is introduced.
  - `speaking`: waveform or pulse animation. Fires while the agent's TTS audio is playing.
- **FR-304**: State transitions MUST appear on screen within ≤ 200 ms of the underlying agent state change.
- **FR-305**: After a successful checkout, the page MUST prominently display the real `checkNumber` (the largest visual element on the page) along with the item count line "[count] item" / "[count] items".
- **FR-306**: After a successful checkout, the page MUST render a "New Order" button.
- **FR-307**: Pressing "New Order" MUST clear the on-screen check number, clear the cart panel, transition the visual state back to `idle`, and disconnect the prior LiveKit session so a fresh "Start Order" click will begin a new session with a fresh cart.

### Interruption / barge-in

- **FR-401**: The system MUST support voice barge-in: when the user begins speaking detectably while the agent is in the `speaking` state, the agent's audio output MUST be cut within ~300 ms and the agent MUST transition to `listening` state.
- **FR-402**: The agent MUST NOT resume the interrupted utterance after the user's barge-in ends. The next agent response MUST be derived from the user's new utterance against the current session state.
- **FR-403**: If a tool call (e.g. `add_to_cart`, `place_order`) was already in flight at the moment of barge-in, the system MUST allow that call to complete; its result MUST be reflected in the session/cart state, and the agent's next response MUST acknowledge that result rather than ignore it.

### Out of scope (unchanged from Phase 1)

- **FR-501**: Payment, settlement, tendering, receipts — out of scope. Checks remain `open`.
- **FR-502**: Modifiers beyond what the menu encodes (size, milk type, sugar level, decaf, "extra hot", etc.) — silently stripped per Phase 1 FR-016a; never sent to POS.
- **FR-503**: Food, combos, condiments — out of scope.
- **FR-504**: Persistence beyond the running process; user accounts; multi-tenant isolation — out of scope.
- **FR-505**: Multi-language support — English only.
- **FR-506**: Mobile-specific UI — out of scope. Desktop browser only.

### Key Entities

- **Cart** *(new)*: A per-session ordered list of line entries. Each entry has a canonical menu item name (one of the 12 from the Phase 1 menu) and a positive integer quantity. The cart's summed quantity MUST be ≤ 10. The cart is created empty at session start, mutated by `add_to_cart` / `remove_from_cart`, cleared on successful `place_order`, and discarded when the session ends. There is exactly one cart per Voice Session.
- **Voice Session** *(extended from Phase 1)*: Adds one Cart and a no-progress turn counter to the existing Phase 1 lifecycle. Lifecycle transitions are otherwise unchanged. Sessions now end on: user "End Session", successful checkout, "New Order" reset, the inherited Phase 1 silence-end (FR-008a, ~14s of no usable speech), or two consecutive `place_order` failures (Phase 1 FR-024a applied to the cart).
- **Check** *(extended from Phase 1)*: Now contains 1–10 line items (quantities summed). Identified externally by `checkNumber`. Status remains `open`.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-201**: A customer can build a 3-item cart (e.g. "two lattes and an espresso, that's it") and hear a real check number in under 25 seconds end-to-end on a typical broadband connection.
- **SC-202**: For each tested multi-item utterance — one composite ("two lattes and an espresso"), one over-multiple-turns ("a cappuccino"… "and an iced latte"), and one with mid-cart correction ("a latte… make it two lattes") — the resulting POS check exactly reflects the customer's intended cart in 100% of nominal-network trials, with each canonical name represented at most once in the `menuItems` array.
- **SC-203**: When the user requests a single-item quantity > 5, the agent confirms-or-splits in 100% of trials and never silently issues an `add_to_cart` call with `quantity > 5`.
- **SC-204**: When `get_cart` is asked, the agent's spoken read-back matches the actual session cart in 100% of trials (no hallucinated or forgotten items).
- **SC-205**: On successful checkout, the on-screen check number and the spoken check number match the POS-recorded `checkNumber` in 100% of trials, and the spoken/displayed item count equals the sum of cart quantities in 100% of trials.
- **SC-206**: The cart panel reflects every `add_to_cart` / `remove_from_cart` within 1 second of the agent's tool call in ≥ 95% of observations during a multi-turn order.
- **SC-207**: Visual state transitions (idle / listening / thinking / speaking) appear on screen within 200 ms of the underlying state change in ≥ 95% of observations.
- **SC-208**: A user-spoken interruption while the agent is speaking results in the agent's audio stopping within ~300 ms in ≥ 90% of trials, and the agent processes the new utterance against the current cart in 100% of trials where audio was successfully captured.
- **SC-209**: When the cart total reaches 10 and the user requests more, the agent declines or partial-fills in 100% of trials and never lets the cart exceed 10 total quantity.
- **SC-210**: After 4 consecutive non-progressing user turns, the agent re-prompts with an order-focused question on the next response in 100% of trials.
- **SC-211**: Phase 1's silence handling continues to fire under Phase 2: ~7s of no usable speech triggers exactly one re-prompt, and ~14s of total silence ends the session with a goodbye line, in 100% of trials, with no `place_order` call made and any cart contents discarded.
- **SC-212**: After successful checkout, pressing "New Order" returns the page to a clean idle state — empty cart panel, no displayed check number — within 1 second in 100% of trials.
- **SC-213**: The "never fabricate a check number" guarantee from Phase 1 (SC-008) holds: in 0% of failed-checkout trials does the agent or page surface a check number.

## Assumptions

- **Phase 1 contracts persist verbatim**: POS contract, env-var contract, auth flow, idempotency-per-call, fixed organization / location / RVC / employee / order-type / tender values, and the 12-item menu identity are unchanged. Phase 2 only changes how `menuItems` is populated (multiple entries with quantities) and the agent's tool surface.
- **Cart state lives in memory only**: The cart is per-session, in-process state. A backend restart, a tab close, or the user pressing "New Order" loses the cart. No database, no Redis, no cross-session continuity.
- **One cart per LiveKit room/session**: Multi-user / multi-cart in one session is not a thing here. The demo is one customer per session.
- **English-only quantity words**: Numbers are recognized in English ("one"–"five") and as digits. No localized number words.
- **Visual states are best-effort, not real-time-guaranteed**: The 200 ms / 1 s on-screen latency targets are demo SLOs, not hard correctness constraints; SC-206 / SC-207 record them as observed-percentage metrics, not pass/fail FRs.
- **Barge-in relies on LiveKit's built-in voice-activity detection**: There is no custom VAD layer; cutoff timing depends on the platform's VAD characteristics. The ~300 ms target is best-effort.
- **The "split into multiple add_to_cart calls" approach for quantities > 5 is the LLM's responsibility to orchestrate**: The tool layer enforces ≤ 5 per call and ≤ 10 total. The LLM is expected to plan multiple calls when needed; no special tool exists for "bulk add".
- **Re-prompt phrasing is not enforced verbatim**: FR-210 wording is illustrative. Any phrasing that (a) acknowledges the user is not progressing and (b) directs them to ordering from the menu satisfies the requirement.
- **No telemetry beyond logs**: Counter values, timer firings, and barge-in detections are observable in service logs only; there is no metrics/analytics surface in Phase 2.
