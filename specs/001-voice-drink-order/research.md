# Phase 0 Research: Voice Drink Order

**Date**: 2026-05-08
**Plan**: [plan.md](./plan.md)

This file resolves the open technical questions identified in `plan.md`'s Technical Context. Each entry: Decision → Rationale → Alternatives.

---

## R-1: Gemini integration path — LiveKit Google plugin vs direct `google-genai`

**Decision**: Start with `livekit-plugins-google`'s `LLM` adapter pointed at `gemini-2.5-flash-lite`. If function-calling reliability turns out to be flaky for `place_order` during smoke testing (e.g., the model emits text instead of a tool call, or the plugin drops the tool result), fall back to a thin custom `LLM` subclass that wraps `google-genai`'s `chat.send_message_stream(... tools=[...])` directly.

**Rationale**:
- The plugin path is the boring choice. It already wires audio framing, streaming, and the LiveKit turn loop; no need to re-implement that just for tool calling.
- Gemini 2.5 Flash-Lite supports function calling natively in the public Google GenAI API; the LiveKit plugin exposes Gemini's tool format.
- Starting with the plugin and falling back keeps the plugin's lifecycle/cancellation guarantees by default. We only swap if we measure a problem.
- A direct `google-genai` integration is plan-able but adds maintenance surface (we own the streaming, the cancellation, the audio<>text bridging) for no benefit unless the plugin proves inadequate.

**Alternatives considered**:
- *Direct `google-genai` from day one*: rejected. Premature de-abstraction; adds work that may never be needed.
- *Use OpenAI-compatible adapter pointed at a Gemini-compatible gateway*: rejected. Constitution II fixes Gemini, not "any LLM behind an OpenAI API." Indirection would obscure tool-call semantics.
- *Use Gemini 2.5 Flash (full) instead of Flash-Lite*: rejected. Constitution II fixes the model.

**Implementation notes**:
- Tool registration goes through whatever decorator/registration interface the plugin offers (typically `@function_tool` or equivalent). The `place_order` tool's JSON schema is defined in `contracts/place_order.tool.md`.
- If we fall back to direct `google-genai`, the Gemini `tools` field uses the `function_declarations` shape; same JSON schema applies.

---

## R-2: Default ElevenLabs English voice for TTS

**Decision**: Use the ElevenLabs default voice `Rachel` (voice id `21m00Tcm4TlvDq8ikWAM`) as the placeholder default in `.env.example`. The actual voice id MUST come from the env (`ELEVENLABS_VOICE_ID`) — code does not hardcode it.

**Rationale**:
- `Rachel` is part of ElevenLabs' default voice library, available on all plan tiers including Free, and is a clear neutral US English voice well-suited to short transactional speech.
- Putting the id in env (not hardcoded) means a designer can swap voices without a code change, while still satisfying Constitution V (env-driven config).
- Flash v2.5 supports the standard voice library; no model-specific voice is required.

**Alternatives considered**:
- *Pick a custom-cloned voice*: rejected. Adds setup overhead and a vendor dependency outside the demo's scope.
- *Hardcode the default in the source*: rejected per Constitution V (env only) and per the demo's voice tunability needs.
- *Make voice selection a per-session frontend choice*: rejected. Out of scope for Phase 1; user input prescribes "default English voice and set it in config".

---

## R-3: How to end the LiveKit session from the agent side after the goodbye line

**Decision**: After speaking the final goodbye (FR-006 / FR-024a / FR-008a end-of-session paths), the agent calls the LiveKit Agents API's session-close method (in 1.x: `session.aclose()` or returning from the entrypoint coroutine after awaiting the final TTS playout). The frontend observes the room disconnect and transitions the status indicator to `done`.

**Rationale**:
- Returning from the entrypoint is the framework-blessed clean shutdown path; LiveKit closes the agent's connection to the room cleanly, the SFU drops the participant, and the browser client receives a `Disconnected` event.
- Awaiting the final TTS to flush before close avoids cutting off the goodbye mid-sentence (the framework exposes a "wait for playout" primitive on the speech handle).

**Alternatives considered**:
- *Disconnect from the frontend side after detecting "Thank you."*: rejected. Brittle (depends on agent text content); race condition with goodbye audio playout.
- *Leave the room open and let inactivity timeout it*: rejected. Wastes LiveKit minutes and contradicts FR-006 ("the agent MUST say goodbye and end the session").

**Implementation notes**:
- The "end the session" branches in the system prompt do not actually invoke any tool; the agent just speaks and returns. The Python entrypoint code is what observes the order-confirmed/abandoned/failed-twice state and exits the session loop, then awaits the speech handle and closes.

---

## R-4: ~7s silence handling (FR-008a)

**Decision**: Implement silence handling as an explicit wall-clock timer in `agent.py`'s entrypoint loop, not via VAD configuration. Two `asyncio.wait_for(..., timeout=7)` waits guard the listening windows: one before the first prompt-after-greeting, one after the re-prompt. On timeout the agent speaks the appropriate line and either re-prompts (first timeout) or exits (second timeout).

**Rationale**:
- LiveKit's Silero VAD plugin handles speech-vs-silence framing for STT, not session-level inactivity. Trying to abuse VAD for inactivity timeouts couples two concerns.
- An explicit timer is trivial to implement and easy to reason about. The "~7 seconds" wording in FR-008a tolerates ±1s; a wall-clock timer is the most direct match.
- Keeping silence handling in agent code means it runs even if the user briefly speaks but the STT returns nothing intelligible (the agent code can re-arm the timer on each "transcript came back empty" event).

**Alternatives considered**:
- *Configure VAD to emit a "long silence" event*: rejected. VAD is for audio framing; misusing it would bury the timeout policy.
- *No silence handling, rely on user clicking End Session*: rejected. Spec FR-008a is explicit.
- *Per-turn STT-finalize timeout*: viable but more invasive; the explicit wall clock in the loop is simpler and equivalent.

---

## R-5: Idempotency id on the FR-029 transparent 401-refresh retry — same id or new id?

**Decision**: Use a **new** `uuid.uuid4().hex` for the retry call. Do NOT reuse the first attempt's id.

**Rationale**:
- Constitution VI states `idempotencyId` MUST be generated fresh per call (UUID v4). It does not carve out a "retry" exception.
- The first call returned 401, which means the POS rejected it before processing — so there is no risk of a duplicate check from the new id; the first call had no effect.
- If we reused the same id on retry, we would be relying on POS-side dedup machinery to do the right thing for an as-yet-unprocessed request. That is a bet on server behavior we don't need to make: the simpler invariant is "every `POST /checks` carries a fresh id".
- This rules out a class of weird edge cases (server processed-but-returned-401, request body cached cross-call, etc.) by construction.

**Alternatives considered**:
- *Reuse the first id*: rejected. Bets on dedup behavior we can't observe; weakens the Constitution VI invariant.
- *Caller passes the id in*: rejected. Constitution VI requires generation **inside** the client. Pulling it up would let bugs in agent.py reuse ids.

**Implementation notes**:
- `pos_client.create_check(menu_item_id)` takes ONLY the menu item id. The id is generated inside, just before the request body is built. The retry call lives inside `create_check` (or a private helper) so the same generation invariant holds.

---

## Decisions summary

| ID | Decision | Effort |
|---|---|---|
| R-1 | LiveKit Google plugin first; fall back to `google-genai` direct only if tool-calling proves flaky. | Default (no extra work). |
| R-2 | Default voice id `21m00Tcm4TlvDq8ikWAM` (`Rachel`) in `.env.example`. | One config line. |
| R-3 | End session via framework's session-close after awaiting TTS playout. | A few lines in entrypoint. |
| R-4 | Silence handling via explicit wall-clock timer in the entrypoint loop. | A small helper around the listen step. |
| R-5 | Fresh UUID v4 on every `POST /checks`, including the FR-029 retry. | Falls out of the `create_check` design. |

No `NEEDS CLARIFICATION` markers remain.
