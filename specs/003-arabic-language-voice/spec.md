# Feature Specification: Bilingual Voice Order — Arabic Language Selector (Phase 3)

**Feature Branch**: `003-arabic-language-voice`
**Created**: 2026-05-08
**Status**: Draft
**Input**: User description: "i want to add an arabic language with elvenlabs voice id tUXHogBOJVTxEBz7fSle , this should be in a drop down select menu between the english current and the arabic, and i want also for both language to end the call after saying the order number"

## Relationship to Phase 2

Phase 3 is **additive** on top of Phase 2 (`specs/002-multi-item-voice-order/spec.md`). Everything in Phase 2 continues to hold unless overridden here:

- The cart model (per-session, ≤10 total quantity, merged entries by canonical name) is unchanged (Phase 2 FR-201 / FR-208).
- The four-tool surface — `add_to_cart`, `get_cart`, `remove_from_cart`, `place_order` — is unchanged (Phase 2 FR-212).
- The 12-item drink menu, canonical names, aliases, and `menuItemId` mapping are unchanged (inherited from Phase 1 FR-009 through FR-014).
- POS contract, auth flow, idempotency-per-call, and the multi-item `/checks` payload shape are unchanged (Phase 1 + Phase 2 FR-205).
- Cart-cap, no-progress re-prompt rail (FR-208 / FR-209 / FR-210) and Phase 1's silence handling (FR-008a, 7s re-prompt → 14s end) are unchanged.
- Frontend cart panel, four visual states (idle / listening / thinking / speaking), barge-in, and "New Order" reset are unchanged (Phase 2 FR-301 through FR-307, FR-401 through FR-403).

Phase 3 supersedes one Phase 2 requirement explicitly: **FR-505 (English-only) is replaced by FR-601 below** — the system now supports two languages, English and Arabic, selected per session.

Phase 3 introduces three things and only three things:

1. A **language selector** on the pre-session screen (dropdown between English and Arabic).
2. **Arabic TTS** via ElevenLabs voice ID `tUXHogBOJVTxEBz7fSle` and Arabic STT/LLM handling, so the entire conversation — greeting, confirmations, re-prompts, checkout line, error lines, goodbye — runs in Arabic when Arabic is selected.
3. A small wording reaffirmation that **applies to both languages**: after the agent speaks the post-checkout confirmation containing the real check number, the session ends (this is already Phase 2 behavior for English; Phase 3 makes it explicit that the equivalent Arabic confirmation triggers the same close).

## Clarifications

### Session 2026-05-08

The following items remain to be answered by the requester before `/speckit-plan` runs:

- **Q1 (UI translation scope)**: When Arabic is selected, should the on-screen UI (page title, "Start Order" button, cart panel headings, status pill text, "New Order" button, transcript label) be translated to Arabic with right-to-left layout, or should only the *spoken* language change while the UI stays in English left-to-right? See FR-606 [NEEDS CLARIFICATION].
- **Q2 (drink name pronunciation in Arabic)**: When the agent speaks back drink names in Arabic responses (e.g. confirming "added a latte"), should the drink names be spoken in Arabic translations / transliterations (e.g. "لاتيه", "كابتشينو", "إسبريسو", "أمريكانو مثلج") or kept as English canonical names embedded in the Arabic sentence (the loanword pattern common in Gulf cafés, e.g. "تمت إضافة latte")? See FR-604 [NEEDS CLARIFICATION].

These are scoped clarifications, not blockers — reasonable defaults are documented in the Assumptions section so planning can proceed if the requester does not answer.

## User Scenarios & Testing *(mandatory)*

### User Story 1 — Choose language before starting (Priority: P1)

A walk-up customer arrives at the demo screen. Before they click "Start Order", they see a clearly visible language selector with two options — English (default, currently selected) and Arabic — and pick the one they prefer. The chosen language is locked for that whole session: the greeting, every confirmation, the re-prompts, and the goodbye all come back in that language with the matching voice.

**Why this priority**: This is the entry point for the entire feature. Without a language selector that locks in before the session starts, the rest of the Arabic experience can't be exercised.

**Independent Test**: Load the page fresh, verify the language dropdown is visible next to (or above) the "Start Order" button and is set to English by default. Switch it to Arabic, click "Start Order". Verify the very first audio the agent speaks is the Arabic greeting using voice `tUXHogBOJVTxEBz7fSle`, not English.

**Acceptance Scenarios**:

1. **Given** the page has just loaded in idle state, **When** the user inspects the controls, **Then** a language selector with exactly two options labelled "English" and "العربية" (or "Arabic") is visible, and it is set to English by default.
2. **Given** the user has not yet started a session, **When** they change the dropdown from English to Arabic, **Then** the selection persists visually until they either change it again or click "Start Order"; nothing else on the page changes (no premature TTS, no session connection).
3. **Given** the user selected Arabic and clicked "Start Order", **When** the LiveKit session connects, **Then** the agent's first spoken line is the Arabic greeting (e.g. "مرحبًا بك في سوشيال كوفي. ماذا تودّ أن تطلب؟"), rendered with ElevenLabs voice ID `tUXHogBOJVTxEBz7fSle`, and the displayed transcript shows the Arabic text.
4. **Given** the user selected English and clicked "Start Order", **When** the session connects, **Then** the agent's first spoken line is the existing English greeting ("Hi, welcome to Social Coffee. What would you like to order?") with the existing English voice — i.e. the English path is unchanged from Phase 2.
5. **Given** a session is active in Arabic, **When** the user opens the language dropdown, **Then** the dropdown is disabled (or otherwise prevents change); changing language requires ending the current session first. Pressing "New Order" after checkout returns to idle and re-enables the dropdown.

---

### User Story 2 — Order multiple drinks fully in Arabic (Priority: P1)

An Arabic-speaking customer talks to the agent in Arabic. They order several drinks (e.g. "لاتيه واحد و إثنين كابتشينو"), can ask the agent to read back what they have so far ("شو اللي طلبته؟"), can correct themselves ("ألغي اللاتيه"), and check out ("هذا كل شيء" / "خلصنا"). The agent understands their Arabic, calls the existing Phase 2 cart tools with the same canonical English menu names, and replies in Arabic with the matching voice. At checkout the agent speaks the real `checkNumber` in Arabic and the session ends.

**Why this priority**: This is the headline Phase 3 capability. A language selector that doesn't actually let you complete an order in Arabic delivers no value.

**Independent Test**: Pick Arabic, click Start Order. Say (in Arabic) "لاتيه و إثنين إسبريسو". Verify the agent confirms in Arabic, the cart panel shows Latte × 1 and Espresso × 2, and the agent's reply uses the Arabic voice. Then say "هذا كل شيء". Verify the agent speaks the real check number in Arabic, the on-screen check number matches, and the session ends after the confirmation finishes playing.

**Acceptance Scenarios**:

1. **Given** an Arabic session, **When** the user says a drink name in Arabic with a quantity ("ثلاث لاتيهات", "إثنين كابتشينو", "لاتيه مثلج"), **Then** the agent calls `add_to_cart` with the correct **canonical English name** (`Latte`, `Cappuccino`, `Iced Latte`) and the correct quantity, and the cart panel updates to that English canonical name with the correct quantity.
2. **Given** an Arabic session with a non-empty cart, **When** the user asks "شو في طلبي؟" (or any equivalent Arabic phrasing for "what's in my order?"), **Then** the agent calls `get_cart` and reads the cart back in Arabic — with the exact items from the tool result, not from prior conversational memory.
3. **Given** an Arabic session, **When** the user says an Arabic checkout phrase ("هذا كل شيء", "خلصنا", "اطلب", "تمام", "هذا كل اللي بدي"), **Then** the agent calls `place_order` exactly once and the same Phase 2 POS payload semantics apply (one `/checks` POST, all cart items with quantities).
4. **Given** the POS returns a successful check (Phase 2 FR-205), **When** the agent confirms, **Then** the agent speaks the Arabic equivalent of "Your order is in. Your check number is [N]. Thank you." (suggested wording: "تم تسجيل طلبك. رقم طلبك [N]. شكرًا لك.") with `[N]` being the real `checkNumber`, and the on-screen check number shows the same `[N]`.
5. **Given** the same scenario as the previous, **When** the Arabic confirmation finishes playing, **Then** the LiveKit session ends — the same end-of-session behavior Phase 2 already gives the English path (FR-610).
6. **Given** an Arabic session, **When** the user names something off-menu in Arabic ("شوكولاتة ساخنة"), **Then** the agent declines in Arabic and suggests the closest on-menu item by its canonical name (Phase 1 FR-015 behavior, voiced in Arabic).
7. **Given** an Arabic session, **When** the cart total reaches the cap of 10 and the user requests more, **Then** the agent enforces FR-208 the same way as English — declines / partial-fills, explains the cap in Arabic, suggests checkout.

---

### User Story 3 — End the session cleanly after the order number is spoken (Priority: P1)

In both languages, after the agent has spoken the real check number as part of the post-checkout confirmation, the session ends — the user is not left waiting on an open mic, the LiveKit room disconnects, and the page returns to a state where pressing "New Order" starts a fresh session. Phase 2 already does this in English; Phase 3 makes it explicit that the equivalent Arabic confirmation triggers the exact same close.

**Why this priority**: This is the user-facing reason they asked for the feature ("end the call after saying the order number"). It is a behavioral parity requirement — same close semantics, two languages.

**Independent Test**: In each language separately, place a successful order. Time from the last syllable of the spoken check number to the moment the LiveKit room shows as disconnected. Verify (a) it disconnects within ~1 second of TTS playout finishing, (b) the page shows the post-checkout screen with the real check number and a "New Order" button, (c) the language dropdown is re-enabled after pressing "New Order".

**Acceptance Scenarios**:

1. **Given** an English session that has just placed a successful order, **When** the agent finishes speaking the English confirmation containing the check number, **Then** the LiveKit session closes within ≤ 1 s of TTS playout end (Phase 2 behavior preserved).
2. **Given** an Arabic session that has just placed a successful order, **When** the agent finishes speaking the Arabic confirmation containing the check number, **Then** the LiveKit session closes within ≤ 1 s of TTS playout end — identical close semantics to the English path.
3. **Given** the session has just closed after a successful checkout in either language, **When** the user looks at the page, **Then** the prominent check number, the item-count line, and the "New Order" button are all visible (Phase 2 FR-305 / FR-306 unchanged), and the language dropdown is re-enabled.
4. **Given** the user pressed "New Order" after an Arabic session, **When** the page returns to idle, **Then** the language dropdown retains its last selection (Arabic) so the next session continues in Arabic by default — but the user can change it back to English before clicking "Start Order".

---

### Edge Cases

- **Language mismatch**: User selects Arabic but starts speaking in English mid-session (or vice versa). The agent should respond in the **selected language**, not switch automatically. STT may transcribe the cross-language utterance imperfectly; if the agent cannot confidently match the utterance to a canonical menu item, it falls back to the existing ambiguous-request behavior (Phase 1 FR-015, voiced in the selected language).
- **Language selector hidden during active session**: Mid-session attempts to change language are ignored — the dropdown is disabled (User Story 1, scenario 5). There is no "switch language now" feature.
- **POS failure in Arabic session**: The agent speaks the failure line in Arabic (suggested: "عذرًا، لم أتمكن من الاتصال بنظام المطبخ. يرجى المحاولة مرة أخرى."). All other Phase 1 / Phase 2 failure semantics (one retry, then goodbye, cart preserved on first failure) hold.
- **Silence in Arabic session**: 7-second re-prompt and 14-second goodbye lines are spoken in Arabic. The 7s/14s timing budget itself is unchanged from Phase 1 FR-008a.
- **No-progress re-prompt in Arabic**: After 4 consecutive non-progressing turns, the Arabic re-prompt is the Arabic equivalent of "Would you like to order something from the menu?" (FR-210 wording is already not enforced verbatim per Phase 2 Assumptions; this stays loose in Arabic too).
- **First page load with no language selection persisted**: Default is English (matches current behavior). No localStorage / cookie persistence of the choice across page reloads is required for this phase — the selection only persists within a single page lifetime.
- **Mixed-language drink names**: Even in Arabic mode, the canonical menu identity (`Latte`, `Iced Americano`, `Spanish Latte`, etc.) is the only thing sent to the POS — the cart panel, the POS payload, and the matching layer all operate in English canonical names regardless of the selected voice language.
- **Voice ID misconfigured**: If the Arabic voice ID env var is missing or invalid, the agent must fall back to a documented behavior — startup fails fast with a clear log line (consistent with Phase 1 startup-auth pattern), rather than silently using the English voice for an Arabic session.
- **Browser TTS unavailable for the dropdown UI**: The dropdown is a plain HTML `<select>`; it does not need TTS. No edge case here beyond standard form rendering.

## Requirements *(mandatory)*

> Phase 3 requirements are numbered in the **FR-6xx** range to avoid collision with Phase 1 (FR-0xx) and Phase 2 (FR-2xx / FR-3xx / FR-4xx / FR-5xx).

### Language model

- **FR-601**: The system MUST support exactly two voice languages: **English** and **Arabic**. This requirement supersedes Phase 2 FR-505 (English-only). No additional languages are in scope for this phase.
- **FR-602**: A "voice language" choice MUST be made before each LiveKit session begins, and that choice MUST remain fixed for the entire lifetime of that session. Switching language mid-session is out of scope; it requires ending the current session and starting a new one.
- **FR-603**: When **Arabic** is the selected voice language, the agent MUST:
  - synthesize TTS using ElevenLabs voice ID `tUXHogBOJVTxEBz7fSle`,
  - run STT in a configuration that recognizes spoken Arabic,
  - generate every spoken line — greeting, confirmations, ambiguity / off-menu / cap-reached / failure / silence-re-prompt / no-progress / goodbye / checkout — in natural Arabic.
- **FR-604**: When the agent speaks back drink names in Arabic responses, the drink-name rendering MUST be consistent within a session — either always Arabic translations / transliterations or always English loanwords embedded in the Arabic sentence. **[NEEDS CLARIFICATION: which of the two — Arabic translations vs. English loanwords — is preferred? Default assumed in Assumptions if unanswered.]** Regardless of the spoken rendering, the cart panel and the POS payload MUST always use the canonical English menu name (the Phase 1 menu identity is unchanged).
- **FR-605**: When **English** is the selected voice language, the agent's behavior MUST be byte-for-byte identical to the existing Phase 2 English behavior — same greeting, voice (current `ELEVENLABS_VOICE_ID` env var or default), STT config, system prompt content, and confirmation wording. Phase 3 MUST NOT regress the English path.

### Frontend selector

- **FR-606**: The pre-session page MUST render a visible language selector — a `<select>` dropdown — with exactly two options: English (default) and Arabic. The selector MUST be reachable by keyboard (focusable, operable with arrow keys / Enter), and visible without scrolling on a typical desktop viewport. **[NEEDS CLARIFICATION: when Arabic is selected, does the rest of the on-screen UI also translate to Arabic with right-to-left layout, or does only the spoken language change? Default assumed in Assumptions if unanswered.]**
- **FR-607**: The selector's value MUST default to English on first page load. If the user changes the selection during the same page lifetime, the most recent choice is retained until they change it again. There is no requirement to persist the choice across page reloads.
- **FR-608**: The selector MUST be disabled (greyed out, not operable) for the entire duration of an active LiveKit session — from the moment "Start Order" is clicked through to the moment the session ends (successful checkout, "End Session", "New Order" reset, or any silence / failure path). The selector becomes operable again whenever the page is in the idle state.
- **FR-609**: The user's selection at the moment they click "Start Order" MUST be the language used for the resulting session. Late changes (changes made after the click but before the session connects) MUST NOT take effect for that session.

### Session end behavior (parity across languages)

- **FR-610**: After the agent speaks the post-checkout confirmation containing the real `checkNumber` in either language, the LiveKit session MUST be closed (the room disconnected, the agent's worker shutdown initiated) within ≤ 1 s of TTS playout completion. This is the existing Phase 2 close behavior for English — Phase 3 explicitly requires the Arabic confirmation to trigger the same close, with no additional confirmations, follow-up questions, or open-mic period after the check number is spoken.
- **FR-611**: The post-checkout confirmation in Arabic MUST contain the real numeric `checkNumber` in spoken form (the digits as Arabic speakers would naturally hear them; either Eastern Arabic numerals or Western numerals pronounced in Arabic is acceptable as long as the value is unambiguous), AND the page MUST display the same `checkNumber` as the prominent on-screen element (Phase 2 FR-305 unchanged). The "never fabricate a check number" guarantee from Phase 1 SC-008 holds regardless of language.

### Configuration

- **FR-612**: The Arabic voice ID `tUXHogBOJVTxEBz7fSle` MUST be configurable via an environment variable (suggested name: `ELEVENLABS_VOICE_ID_AR`). If the var is unset, the agent MUST use `tUXHogBOJVTxEBz7fSle` as the documented default. There is no equivalent change for English on the user's instructions — the existing `ELEVENLABS_VOICE_ID` continues to govern English voice and is unchanged.
- **FR-613**: At startup, the agent MUST validate that an Arabic voice ID resolves to a non-empty string (either from env or the FR-612 default). If validation fails, startup MUST fail fast with a clear log message — consistent with the Phase 1 startup-auth pattern — rather than silently degrading.

### Out of scope (Phase 3)

- **FR-614**: Persisting the selected language across page reloads (localStorage / cookie / server-side preference) — out of scope.
- **FR-615**: Languages beyond English and Arabic (e.g., French, Spanish) — out of scope.
- **FR-616**: Mid-session language switching — out of scope; requires a fresh session.
- **FR-617**: Per-utterance auto-detection of language (e.g. user starts in Arabic, switches to English mid-sentence, agent follows automatically) — out of scope.
- **FR-618**: Dialect selection within Arabic (Gulf vs. Levantine vs. Modern Standard Arabic) — out of scope; the chosen voice and the LLM's natural Arabic style govern dialect implicitly.
- **FR-619**: Dual-language transcript display (showing both Arabic and English translations side by side) — out of scope.

### Key Entities

- **Voice Language** *(new)*: A per-session, immutable selection chosen on the idle screen before "Start Order" is clicked. Two values: `en` (English, default, current voice) and `ar` (Arabic, voice `tUXHogBOJVTxEBz7fSle`). Determines TTS voice, STT recognition language, and the language of every line the agent speaks for the duration of the session. Discarded with the session.
- **Voice Session** *(extended from Phase 2)*: Now carries a Voice Language attribute fixed at creation time. All other Phase 2 attributes (cart, no-progress turn counter, lifecycle transitions) are unchanged.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-601**: An Arabic-speaking customer can complete a multi-item order in Arabic — selector → multi-item utterance in Arabic → checkout phrase in Arabic → real check number — in 100% of nominal-network trials, with the resulting POS check identical in shape (same canonical names, same quantities) to the equivalent English-spoken order.
- **SC-602**: For the English path, all Phase 2 success criteria (SC-201 through SC-213) continue to hold byte-for-byte after Phase 3 ships — no regression in latency, accuracy, visual-state timing, or check-number fidelity.
- **SC-603**: When Arabic is selected, every spoken line from the agent uses ElevenLabs voice ID `tUXHogBOJVTxEBz7fSle` in 100% of trials; in 0% of Arabic-session trials does the English voice play.
- **SC-604**: When English is selected, the existing English voice plays in 100% of trials; in 0% of English-session trials does voice `tUXHogBOJVTxEBz7fSle` play.
- **SC-605**: After the post-checkout confirmation finishes playing in either language, the LiveKit session disconnects within 1 second in ≥ 95% of trials, and in 0% of trials does the agent leave the session open or ask a follow-up question after speaking the check number.
- **SC-606**: The on-screen check number matches the spoken check number in 100% of trials for both languages (Phase 1 SC-006 / Phase 2 SC-205 generalized).
- **SC-607**: The language dropdown is operable on every fresh page load and disabled during 100% of the active-session interval, in 100% of trials.
- **SC-608**: Switching the dropdown selection on the idle page and clicking "Start Order" results in the chosen language being used for the connected session in 100% of trials (i.e. the click captures the value at click time per FR-609).

## Assumptions

- **Default for Q1 (UI translation scope) if unanswered**: Only the *spoken* language changes; the on-screen UI elements (page title, button labels, status pill, cart heading, transcript label) remain in English with left-to-right layout. This is the smallest-scope interpretation and avoids needing an i18n layer in the page; it can be expanded in a later phase if needed. Planning should proceed under this default unless the requester answers Q1 differently.
- **Default for Q2 (drink name pronunciation in Arabic) if unanswered**: The agent uses **English loanwords embedded in Arabic sentences** for drink names — the common Gulf-café usage pattern. Example confirmation: "تمت إضافة latte. شي تاني؟". This avoids needing curated Arabic translations of all 12 menu items in this phase; Arabic translations can be added later with no contract change. Planning should proceed under this default unless the requester answers Q2 differently.
- **Arabic number recognition**: The agent recognizes Arabic spoken number words for 1–5 ("واحد", "إثنين"/"إثنان", "ثلاثة", "أربعة", "خمسة"), Western digits ("3"), and Eastern Arabic numerals if STT emits them ("٣"). The same `[1, 5]` per-call cap and ≤ 10 total cap from Phase 2 FR-202 / FR-208 apply unchanged.
- **Arabic checkout phrases**: Suggested set the LLM should accept includes "هذا كل شيء", "هذا كل اللي بدي", "خلصنا", "خلاص", "اطلب", "ابعت الطلب", "تمام", "انتهيت" — the LLM is expected to interpret naturally, not match a literal whitelist. Ambiguous Arabic responses ("نعم", "موافق") MUST NOT trigger checkout on their own (parity with FR-207).
- **STT supports Arabic**: ElevenLabs Scribe v2 realtime (or equivalent) supports Arabic well enough for ordering. If the chosen STT requires a per-session language hint, that hint is set to `ar` for Arabic sessions and `en` for English sessions; if the STT auto-detects, the language hint is sent as a quality optimization but not a hard gate. Planning will verify and document the exact configuration.
- **LLM handles Arabic**: The Gemini model in use (or its successor) responds naturally in Arabic given Arabic system prompt content. The system prompt for an Arabic session is the Arabic translation of the Phase 2 English prompt, with the same rules and the same tool surface — only the natural-language layer changes. Tool names, parameter names, and tool argument values stay in English (canonical menu names sent to `add_to_cart` etc.).
- **Voice ID provided by the requester is correct and active**: `tUXHogBOJVTxEBz7fSle` is assumed to be a valid, in-quota ElevenLabs voice ID accessible with the existing `ELEVENLABS_API_KEY`. Planning will not block on independently verifying voice availability; if the voice is invalid at runtime, the FR-613 startup-validation rail is the safety net.
- **Right-to-left rendering of transcript**: If the transcript displays the Arabic agent and user lines, the transcript region's text direction is set to `rtl` for Arabic sessions so Arabic glyphs render correctly, even under the default-Q1 assumption that the rest of the chrome stays LTR. This is a localized concession for the transcript only and does not require a general i18n layer.
- **No language-specific menu**: The 12-item menu is shared between languages; there is no Arabic-only menu and no English-only menu. Drinks are identified by their Phase 1 canonical English names everywhere internally.
- **No analytics on language usage**: No metrics, no aggregation, no telemetry on which language is chosen — log lines only, consistent with Phase 2's no-telemetry assumption.
