# Feature Specification: Voice Drink Order

**Feature Branch**: `001-voice-drink-order`
**Created**: 2026-05-08
**Status**: Draft
**Input**: User description: "Build a browser-based voice agent that lets a user order a single drink by speaking. The agent matches the spoken item against a fixed 13-item drink menu, creates an open check via the Simphony POS API, and reads back the real check number to the user."

## Clarifications

### Session 2026-05-08

- Q: Menu count — the input said "13-item menu" but only 12 drinks were named. Is the menu actually 12 items, or is a 13th drink missing? → A: Menu is exactly 12 items. The "13" was a miscount; remove it from the spec.
- Q: After a POS failure, should the agent keep listening so the user can retry, or end the session? → A: Agent listens for exactly one retry attempt; if that also fails, end the session.
- Q: How should the service handle bearer-token expiry during its lifetime? → A: Lazy refresh — on a 401 from `/checks`, fetch a new token and retry the same call once.
- Q: When a user includes modifiers (size, milk, sweetener) the agent will strip, should the agent acknowledge or silently proceed? → A: ~~Briefly acknowledge stripped modifiers and confirm the base drink before placing the order.~~ **REVISED 2026-05-08 (post-plan):** Silent normalization. The agent strips out-of-scope modifiers (size, milk type, sugar level, decaf, extra shot, temperature words *not* part of a canonical menu name), matches the remaining drink, and calls `place_order` directly with no acknowledgement and no confirmation step. Decision rule for qualifier vs modifier: if the qualifier appears in any canonical menu name (`hot`, `iced`, `spanish`), it is part of the name; otherwise it is an out-of-scope modifier and is dropped.
- Q: How should the agent handle prolonged silence or repeated unintelligible audio? → A: ~7s timeout to re-prompt once; if another ~7s passes with nothing usable, brief goodbye and end the session.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Order a clearly named drink by voice (Priority: P1)

A walk-up customer opens the Social Coffee voice ordering page on a browser, clicks "Start Order" to grant microphone access, hears a short greeting, says the name of one drink that exists on the menu (e.g. "I'll have a cappuccino"), and is told a real check number that has just been opened in the point-of-sale system.

**Why this priority**: This is the entire reason the feature exists. Without it there is no product. A working end-to-end happy path — voice in, real POS check number out — is the minimum viable demo.

**Independent Test**: Can be fully tested by joining the room, saying "one cappuccino please", and verifying that (a) the agent speaks back a check number, (b) the same check number appears in the on-screen confirmation, and (c) the same check exists as an open check in the POS back-office for the menu item Cappuccino.

**Acceptance Scenarios**:

1. **Given** the user is on the order page and has not yet started, **When** they click "Start Order" and grant microphone access, **Then** the session connects and the agent speaks the greeting "Hi, welcome to Social Coffee. What would you like to order?"
2. **Given** the agent is listening, **When** the user says "I'll have a latte", **Then** the agent places one open check for menu item Latte in the POS and speaks back "Your order is in. Your check number is [N]. That's one Latte. Thank you." where [N] is the actual `checkNumber` returned by the POS.
3. **Given** an order has been confirmed, **When** the agent finishes the confirmation line, **Then** the page prominently displays the same check number on screen and the session ends.
4. **Given** the user says a slightly mispronounced or alias form on the menu (e.g. "expresso", "americana", "ice latte"), **When** the agent processes the utterance, **Then** it matches to the canonical menu item (Espresso, Americano, Iced Latte respectively) and proceeds with the order.
5. **Given** the user adds out-of-scope modifiers (e.g. "small latte", "large iced latte with oat milk", "decaf espresso", "extra hot cappuccino", "americano no sugar"), **When** the agent processes the utterance, **Then** it silently strips the modifiers, matches the remaining drink against the menu (Latte, Iced Latte, Espresso, Cappuccino, Americano respectively), and calls `place_order` directly without acknowledging or apologizing for the dropped modifiers.

---

### User Story 2 - Handle off-menu and ambiguous requests (Priority: P2)

A customer asks for something the shop does not serve, or names a category broad enough that several menu items would qualify. The agent must not silently substitute or invent items; it must either redirect the customer to the closest real menu option or ask one short clarifying question.

**Why this priority**: Real customers will not always read off the menu. Without graceful fallback the agent will either refuse work it could fulfill (poor UX) or worse, place an order the customer didn't actually request (POS data integrity).

**Independent Test**: Speak (a) "I'd like a matcha" and verify the agent says it isn't available and suggests an on-menu drink; (b) "give me a coffee" and verify the agent asks one clarifying question listing 2–3 on-menu options instead of guessing.

**Acceptance Scenarios**:

1. **Given** the agent is listening, **When** the user names an item not on the menu (e.g. "matcha latte", "hot chocolate", "tea"), **Then** the agent says the item is not available and suggests the closest on-menu drink by canonical name, and does NOT call the order tool.
2. **Given** the agent is listening, **When** the user says something ambiguous like "coffee" or "something with espresso", **Then** the agent asks exactly one clarifying question that names 2–3 relevant on-menu options and waits for the user's answer before placing any order.
3. **Given** the user said "latte" with no qualifier, **When** the agent resolves the item, **Then** it selects the canonical "Latte" option (not "Hot Latte" or "Spanish Latte") and proceeds.
4. **Given** the user explicitly said "hot latte", **When** the agent resolves the item, **Then** it selects the "Hot Latte" option distinct from plain "Latte".

---

### User Story 3 - Survive POS or auth failure without lying to the user (Priority: P2)

The downstream POS system can be slow, unreachable, or reject a request. When that happens the agent must tell the customer truthfully that the order didn't go through, and must never speak a fabricated check number.

**Why this priority**: A made-up check number would create operational chaos at the bar (no drink ever appears) and erode trust. This is the single highest-stakes failure mode for the feature.

**Independent Test**: Point the agent at an unreachable POS host (or block the network), say a valid drink, and verify the agent says the kitchen system is unreachable and that no on-screen check number is shown.

**Acceptance Scenarios**:

1. **Given** the POS check-creation call returns a non-2xx response or does not respond within 5 seconds, **When** the agent's order tool returns an error, **Then** the agent says "I'm sorry, I couldn't reach the kitchen system. Please try again in a moment." and no check number is displayed or spoken, and the agent stays listening for one more attempt.
2. **Given** the first POS attempt failed and the agent is listening for the retry, **When** the user speaks a valid drink and the second POS call also fails, **Then** the agent says a brief goodbye and ends the session without spoken or displayed check numbers.
3. **Given** the first POS attempt failed and the agent is listening for the retry, **When** the user speaks a valid drink and the second POS call succeeds, **Then** the agent proceeds with the normal confirmation flow and the real check number is spoken and displayed.
4. **Given** the POS authentication credentials are invalid or the auth endpoint is unreachable at startup, **When** the service initializes, **Then** the service fails to start with a loud error in the logs rather than starting in a degraded state where users could connect and get silent failures.
5. **Given** any failure path, **When** the agent responds, **Then** it never invents or guesses a check number — only values returned by the POS in the `header.checkNumber` field of a successful response are ever spoken or displayed.
6. **Given** the bearer token has expired and the next `/checks` call returns HTTP 401 (FR-029 path), **When** the order tool runs, **Then** the system transparently re-authenticates via `POST /oauth2/token` exactly once and retries the `/checks` call exactly once with a fresh idempotency id; the user hears the normal confirmation and is unaware of the refresh. Logs show one extra auth call.
7. **Given** the bearer token is expired AND the POS is also unreachable (so the FR-029 retry also fails), **When** the order tool runs, **Then** the order tool returns the structured error to the LLM, the agent speaks the FR-024 failure line, and FR-024a's user-driven retry quota begins (one more user attempt allowed).

---

### Edge Cases

- **Silent or unintelligible speech**: If approximately 7 seconds pass with no speech detected, or the user's utterance cannot be transcribed into recognizable words, the agent re-prompts once with a short prompt (e.g. "Sorry, I didn't catch that — what would you like to order?"). If another ~7 seconds pass with nothing usable, the agent says a brief goodbye and ends the session. The agent does not place an order on silence or unintelligible audio.
- **Multiple drinks in one utterance** ("a latte and an americano"): Out of scope for this phase — the agent should pick one and confirm, or ask the user to order one drink at a time. Multi-item orders are explicitly excluded.
- **Modifiers in the utterance** ("large oat-milk latte with no sugar"): The agent silently normalizes — strips the out-of-scope modifiers and places the base drink (Latte). The agent does NOT acknowledge that modifiers were dropped, does NOT apologize, and does NOT ask for confirmation. See FR-016a for the qualifier-vs-modifier decision rule. The agent should not refuse the order over modifiers.
- **The duplicate POS item** (`menuItemId` 20000013 also named "Flat White" but with Arabic name field reading "Iced Latte"): Treated as a known POS data defect; the canonical Flat White used by this feature is `menuItemId` 20000006. The duplicate ID is never sent.
- **User abandons mid-order**: If the user closes the browser tab before the order tool returns, any check that may have been opened in the POS is left as-is (no rollback). This is acceptable for the demo phase since checks remain open by design.
- **User says "yes" / "please" / "thanks" with no drink name**: The agent should not place an order; it should re-prompt for what the user wants.
- **User says a drink name twice in different forms** ("a latte... actually make it an iced latte"): The agent should resolve to the most recently named item before calling the order tool.

## Requirements *(mandatory)*

### Functional Requirements

#### Voice session lifecycle

- **FR-001**: The system MUST present a single web page titled "Social Coffee — Voice Order" with a "Start Order" button that initiates a voice session and grants microphone access.
- **FR-002**: After the session connects, the button MUST change to "End Session" allowing the user to terminate the call manually.
- **FR-003**: The page MUST display a status indicator that reflects one of these states at all times: `idle`, `connecting`, `listening`, `thinking`, `speaking`, `done`.
- **FR-004**: The page MUST display a live transcript panel showing both user and agent turns as they happen.
- **FR-005**: After a successful order is confirmed, the page MUST prominently display the real check number returned by the POS.
- **FR-006**: After the agent finishes the confirmation line for a successful order, the agent MUST say goodbye and end the session.
- **FR-007**: When the session connects, the agent MUST greet the user with exactly one short opener: "Hi, welcome to Social Coffee. What would you like to order?"
- **FR-008**: The system MUST support English only; non-English utterances are out of scope.
- **FR-008a**: When the agent is in the listening state and approximately 7 seconds pass with no detected speech, OR the user's audio cannot be transcribed into recognizable words, the agent MUST re-prompt exactly once with a short re-prompt line and continue listening. If approximately 7 more seconds pass without usable speech after the re-prompt, the agent MUST say a brief goodbye and end the session. This silence handling MUST NOT trigger an order placement.

#### Menu and matching

- **FR-009**: The system MUST recognize exactly the 12 drinks listed in the Drink Menu key entity below, identified by their canonical names and `menuItemId` values, and no others.
- **FR-010**: The system MUST tolerate common speech-to-text variants by matching utterances against the alias list for each drink (e.g. "expresso" → Espresso, "americana" → Americano, "ice latte" → Iced Latte).
- **FR-011**: When the user says "latte" with no qualifier, the system MUST default to the canonical "Latte" item (not "Hot Latte" or "Spanish Latte").
- **FR-012**: When the user says "americano" with no qualifier, the system MUST default to the canonical "Americano" item (not "Hot Americano" or "Iced Americano").
- **FR-013**: When the user explicitly says a qualified form (e.g. "hot latte", "iced americano", "spanish latte"), the system MUST select that distinct item rather than the unqualified default.
- **FR-014**: The system MUST NOT use POS `menuItemId` 20000013 (the mislabeled duplicate "Flat White"); the canonical Flat White MUST always be `menuItemId` 20000006.
- **FR-015**: When the user names something not on the menu, the agent MUST say it isn't available and suggest the closest on-menu item by canonical name, without calling the order tool.
- **FR-016**: When the user's utterance is ambiguous across multiple menu items (e.g. "coffee", "something with espresso"), the agent MUST ask exactly one clarifying question that names 2–3 relevant on-menu options before placing any order.
- **FR-016a**: When the user's utterance contains out-of-scope modifiers, the system MUST silently normalize the utterance and proceed straight to the order without acknowledging, apologizing, or asking for confirmation. Definitions:
  - **Out-of-scope modifiers** (silently dropped): size words (`small`, `medium`, `large`, `regular`); milk types (`oat`, `almond`, `skim`, `whole`, `soy`, `coconut`); sugar/sweetener levels (`no sugar`, `extra sugar`, `sugar-free`, `unsweetened`); preparation words (`decaf`, `extra shot`, `double shot`, `extra hot`, `lukewarm`); and any other adjective that is NOT part of a canonical menu name.
  - **In-scope qualifiers** (part of the canonical name, NOT dropped): the words `hot`, `iced`, and `spanish` when they appear adjacent to a drink name that exists in qualified form on the menu. Specifically: "hot latte" → `Hot Latte` (20000017), "iced latte" → `Iced Latte` (20000016), "iced americano" → `Iced Americano` (20000015), "hot americano" → `Hot Americano` (20000018), "spanish latte" → `Spanish Latte` (20000014).
  - **Decision rule the agent applies**: if a qualifier word in the utterance is part of any canonical menu name, route to that specific qualified item; otherwise treat the qualifier as an out-of-scope modifier and drop it before matching. Examples — "small latte" → `Latte`; "large iced latte with oat milk" → `Iced Latte`; "decaf espresso" → `Espresso`; "extra hot cappuccino" → `Cappuccino` (the `Cappuccino` item has no qualified form, so `extra hot` is a modifier here); "americano no sugar" → `Americano`.

#### Order placement

- **FR-017**: When the agent has identified one specific menu item from the user's utterance, the agent MUST call the `place_order` tool with the canonical menu item name as input.
- **FR-018**: The `place_order` tool MUST create one open check in the Simphony POS with quantity 1 of the chosen item, using the fixed POS contract values supplied for organization, location, revenue center, employee, order type, and tender (these are external constraints, not design choices).
- **FR-019**: The `place_order` tool MUST generate a fresh unique idempotency identifier per call so that duplicate posts under network retry do not create duplicate checks.
- **FR-020**: The `place_order` tool MUST return `{ check_number, item_name, status: "open" }` on success and `{ error: <human-readable string> }` on failure.
- **FR-021**: The `place_order` tool MUST treat any non-2xx POS response, network error, or response taking longer than 5 seconds as a failure, and MUST NOT return a fabricated check number.
- **FR-022**: If `place_order` is somehow invoked with a name not on the 12-item menu, the tool MUST return `{ error: "Item not on menu" }` without contacting the POS.
- **FR-023**: On a successful order, the agent MUST speak back exactly: "Your order is in. Your check number is [checkNumber]. That's one [item name]. Thank you." with `[checkNumber]` being the real value from the POS response and `[item name]` being the canonical menu name. (For Phase 2 multi-item orders the second sentence becomes "That's [count] items. Thank you." — out of scope for Phase 1.) This wording does not violate Constitution principle XII (no payment claims): "your order is in" references the open check being placed, not payment received.
- **FR-024**: On any order-tool failure (POS down, timeout, auth lapse during call), the agent MUST say: "I'm sorry, I couldn't reach the kitchen system. Please try again in a moment." and MUST NOT speak or display a check number.
- **FR-024a**: After speaking the failure line, the agent MUST stay listening for exactly one retry attempt by the same user in the same session. If the retry succeeds, the agent proceeds with the normal confirmation flow. If the retry also fails (POS still unreachable, timeout, or non-2xx), the agent MUST say a brief goodbye and end the session; no further attempts are accepted in that session.
- **FR-025**: The agent MUST NOT speak the price of any item; prices in the test POS are placeholder values.

#### Authentication and configuration

- **FR-026**: The system MUST acquire a POS bearer token at service startup using credentials from environment variables, and MUST attach it as `Authorization: Bearer <token>` on every order request.
- **FR-027**: If the bearer-token fetch fails at startup, the service MUST refuse to start and log a clear error, rather than coming online in a state where order placement would silently fail.
- **FR-028**: The system MUST read the POS base URL and credentials from environment variables; no credentials may be hardcoded in source files.
- **FR-029**: **Backend transparent token refresh — distinct from FR-024a.** When a `/checks` call returns HTTP 401 (token expired or rejected), the system MUST (a) re-authenticate via `POST /oauth2/token` exactly once with the env-var credentials, and (b) retry the original `/checks` call exactly once with the new token, using a freshly generated `idempotencyId`. The retry MUST NOT loop: if the retried call also fails (any non-2xx including 401, transport error, or timeout), the order-tool returns the structured `{ "error": "..." }` to the LLM and the agent then follows FR-024 / FR-024a. The full sequence (first call + token refresh + second call) MUST complete within the 5-second budget of FR-021; if not, the request times out and is treated as a failure. The user never hears anything about this refresh — it is purely backend, observable only in logs. This mechanism is **distinct** from the user-facing FR-024a retry: FR-029 covers stale-token recovery (one transparent retry, no spoken error on the happy path); FR-024a covers genuine POS unavailability (one user-driven retry where the user re-states their drink after hearing the failure line).

### Key Entities

- **Drink Menu**: A fixed catalog of exactly 12 entries. Each entry has a canonical display name (used in agent speech and on-screen confirmations), a numeric `menuItemId` (used in POS calls), and a list of speech aliases (used to tolerate common STT variants). The 12 entries are: Espresso (20000001), Cappuccino (20000002), Cortado (20000003), Latte (20000004), Macchiato (20000005), Flat White (20000006), Americano (20000008), Spanish Latte (20000014), Iced Americano (20000015), Iced Latte (20000016), Hot Latte (20000017), Hot Americano (20000018).
- **Voice Session**: One end-to-end interaction between one customer and the agent in one browser tab. Lifecycle: idle → connecting → listening ↔ thinking ↔ speaking → done. Carries a transcript of user and agent turns and at most one confirmed check number.
- **Check**: An order opened in the Simphony POS containing exactly one drink line. Identified externally by the POS-assigned `checkNumber`. Always created with status `open`; payment/settlement is out of scope. The `checkNumber` is the only POS field surfaced to the user.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: A customer who names a clearly on-menu drink in one utterance can complete the entire order — from clicking "Start Order" to hearing a real check number — in under 15 seconds on a typical broadband connection.
- **SC-002**: For each of the 12 named drinks on the menu, speaking the canonical name results in an open check for the matching POS item in 100% of attempts under nominal network conditions.
- **SC-003**: For each documented alias (e.g. "expresso", "americana", "capuccino", "ice latte", "machiato"), the agent matches to the correct canonical drink in at least 9 of 10 attempts.
- **SC-004**: When the POS is unreachable or returns a non-2xx response, the agent never speaks or displays a check number, and instead delivers the documented apology line in 100% of failure trials.
- **SC-005**: For off-menu requests across a representative test set (matcha, tea, hot chocolate, juice, water), the agent declines and suggests an on-menu drink in 100% of trials and never opens a check.
- **SC-006**: For ambiguous utterances ("coffee", "something with espresso"), the agent asks exactly one clarifying question and proceeds correctly after the user's answer in at least 9 of 10 trials.
- **SC-007**: The on-screen check number displayed after confirmation matches the value spoken by the agent and matches the `checkNumber` recorded in the POS back-office in 100% of successful orders.
- **SC-008**: No fabricated, cached, or guessed check number is ever spoken or displayed; only values returned by a successful POS response are surfaced.

## Assumptions

- **Single-drink, single-turn ordering only**: Modifiers (size, milk type, sweetener, ice level), multi-item orders, food items, condiments, and combo meals are explicitly out of scope for this phase. A customer who orders multiple drinks in one utterance will be guided to one drink.
- **No payment/settlement**: The `/checks` POST leaves the check open by design. There is no tender flow, no receipt, no settlement. The bar/operations side handles closure manually.
- **No end-user authentication**: Anyone who can reach the URL can place an order. This is acceptable for a demo/kiosk-style deployment.
- **No persistence beyond the running process**: Sessions, transcripts, and any in-memory state are lost on service restart. The POS itself is the only durable record.
- **Desktop browser only**: Mobile-specific UI is out of scope. The page must function on a modern desktop browser with microphone access.
- **English only**: The greeting, agent prompts, transcripts, and STT model are all English.
- **Test pricing in the POS is placeholder data**: All items are priced at 1 currency unit in the test POS. Prices are never spoken.
- **POS contract is fixed**: All POS request shapes, headers (`Simphony-OrgShortName: act`, `Simphony-LocRef: actdemo`, `Simphony-RvcRef: 60`), employee reference (112), order type (11), order channel (1), and tender (1002 with amount 1) are external constraints from the integration team and are not subject to redesign in this feature.
- **`expires_in` semantics**: The auth endpoint returns `expires_in` as a Unix timestamp (absolute), not a duration in seconds. Token refresh logic must compare against current time, not add to current time.
- **POS reachable from the agent backend**: The browser does not call the POS directly; the agent backend holds the credentials and bearer token and is the only component that contacts the POS.
