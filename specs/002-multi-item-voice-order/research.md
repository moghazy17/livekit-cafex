# Phase 0 Research: Multi-Item Voice Order (Phase 2)

**Date**: 2026-05-08
**Plan**: [plan.md](./plan.md)

This file resolves the four open technical questions identified in the Phase 2 plan's Technical Context. The Phase 1 stack and integration patterns are inherited verbatim — only Phase 2-specific decisions are recorded here. Each entry: Decision → Rationale → Alternatives.

---

## R-1: How does LiveKit Agents Python expose `agent_state_changed` to the browser?

**Decision**: Primary path: **LiveKit participant attributes**. The `livekit-agents` framework v1.x automatically syncs the agent's state onto the agent participant under the attribute key `lk.agent.state`. The browser SDK observes this via `RoomEvent.ParticipantAttributesChanged` on the agent participant. We listen for that event in `web/app.js`, read `participant.attributes["lk.agent.state"]`, and map to the four UI states (`idle`, `listening`, `thinking`, `speaking`).

We do NOT publish a parallel `voice-order.state` data-channel topic by default. If integration testing reveals the attribute path is unreliable in our pinned `livekit-client` version, we fall back to publishing state on a data-channel topic (`voice-order.state`) from `agent.py`'s existing `agent_state_changed` handler — that handler already exists in Phase 1 (it cancels the silence timer); adding a one-line `local_participant.publish_data` call is a small fallback.

**Rationale**:
- Participant attributes are the framework-blessed path: state stays scoped to the agent participant, with no extra topic to invent or version. Browsers see attribute updates as part of the same room signaling channel they already subscribe to.
- The fallback is cheap (one publish call) and isolated to one event handler, so we keep the option without paying for it preemptively.
- This avoids racing the `voice-order.cart` and `voice-order.check` topics — they remain dedicated to feature data, not transport telemetry.

**Alternatives considered**:
- *Always publish `voice-order.state` from the agent regardless*: rejected. Duplicates information the framework already publishes; one more shape to keep in sync; breaks if the data channel order/timing differs from the attribute update.
- *Poll the agent participant's attributes in a `setInterval`*: rejected. The user explicitly said "No fake timers."
- *Derive state from `RoomEvent.ActiveSpeakersChanged` + heuristics*: this is what Phase 1 currently does, and it cannot distinguish `thinking` from `listening`. Rejected for Phase 2.

**Implementation notes**:
- `web/app.js` listens to both `RoomEvent.ParticipantAttributesChanged` (preferred) and the `voice-order.state` topic (fallback). The state-mapping function uses whichever signal arrives first per state change.
- The attribute value from LiveKit Agents is one of `"initializing"`, `"listening"`, `"thinking"`, `"speaking"` (and possibly others for `connecting`/`done`). We map `"initializing"` → `idle` and any unknown value → `idle` to be safe.
- The `voice-order.state` topic, if used, carries `{"state": "<one of idle|listening|thinking|speaking>"}`.

---

## R-2: LiveKit Agents barge-in behavior for LLM-generated speech and in-flight tool calls

**Decision**: Use the framework's default interruption behavior. No custom barge-in code is required. The Phase 1 wiring already enables it:
- `silero.VAD` is loaded in `_build_session()` and feeds VAD events to the agent loop.
- `session.generate_reply()` and `session.say()` accept `allow_interruptions=True` (default `True` for LLM-generated speech in the LiveKit Agents framework). We override to `False` only for the greeting and the terminal goodbye, where mid-cutting is undesirable.

When the user begins speaking detectably while the agent is in the `speaking` state, the framework cancels the active TTS playout, transitions the agent participant's state to `listening`, and ingests the new utterance. For tool calls already in flight (e.g., an `add_to_cart` that has been issued but not yet returned), the framework does **not** cancel the tool call — it lets the call complete, surfaces the result back to the LLM context, and the next agent reply takes the now-consistent cart state into account. This matches FR-403.

**Rationale**:
- The framework's interruption behavior is already battle-tested across LiveKit demos. Reimplementing it from VAD primitives would add latency, surface area, and cancellation bugs.
- The "tool call survives barge-in" semantic is exactly what we want: cart mutations should not silently roll back when the user interrupts. The next turn observes the actual cart.
- The ~300 ms cutoff target (SC-208) is a Silero+LiveKit characteristic, not something we can tighten with custom code; if the demo needs faster cutoff later, that's a VAD-tuning conversation, not a structural change.

**Alternatives considered**:
- *Custom VAD interrupt handler that explicitly cancels the speech handle*: rejected. Reinvents what the framework already does. Risks double-cancellation and races with the framework's own cleanup.
- *Disable barge-in (`allow_interruptions=False` everywhere)*: rejected. Spec FR-401 requires barge-in. Disabling it would also fail SC-208 outright.
- *Cancel in-flight tool calls on barge-in*: rejected. Specifically forbidden by FR-403 — tool call results must persist across an interruption.

**Implementation notes**:
- The two `session.say()` calls in Phase 1 already pass `allow_interruptions=False` for greeting/goodbye and `allow_interruptions=True` for the silence reprompt. Phase 2 keeps these.
- LLM-generated normal turns use the framework's automatic interruption support — no `allow_interruptions` is set explicitly because the framework's default in `generate_reply` flows is `True`.
- The new no-progress re-prompt (FR-210) is injected via `session.generate_reply(instructions=...)`, which produces an interruptible response — desirable, since the user might respond to the steering nudge with an order while the agent is still speaking it.

---

## R-3: How to inject a one-time re-prompt for the no-progress rail (FR-210)

**Decision**: Use **`session.generate_reply(instructions="...")` with one-shot per-turn instructions** to inject the steering nudge on the next agent turn. The injected instructions tell the model to ask "Would you like to order something from the menu?" while keeping the standing system prompt intact.

The chosen wiring:
1. The closure-state flags `no_progress_turn_count` (int) and `no_progress_reprompt_armed` (bool) live alongside Phase 1's `silence_reprompted` and `pos_failure_count` in `entrypoint`.
2. Reset both on `function_tools_executed` if any executed tool is in `{add_to_cart, remove_from_cart, place_order}`. (`get_cart` does not reset.)
3. Increment `no_progress_turn_count` after each completed user-turn → agent-reply cycle that did not include a progressing tool. The increment fires inside the `agent_state_changed` handler when transitioning from `speaking` back to `listening` (i.e., agent finished its reply), if no progressing tool fired during that turn.
4. When `no_progress_turn_count >= 4` and `no_progress_reprompt_armed == True`, on the **next** user input (detected via `user_input_transcribed`), instead of letting the model auto-generate, call `session.generate_reply(instructions="The user has gone several turns without ordering. Briefly steer them back: ask 'Would you like to order something from the menu?' Do not refuse to chat — just gently redirect.")`. Set `no_progress_reprompt_armed = False`.
5. The flag re-arms only when a progressing tool executes (step 2).

**Rationale**:
- `session.generate_reply(instructions=...)` is the LiveKit Agents v1.x idiom for a one-shot per-turn instruction overlay. It does not mutate the standing system prompt, so the rule re-prompt cannot accidentally persist or compound across subsequent turns.
- Using the existing `function_tools_executed` and `agent_state_changed` events keeps all the rail's state in `entrypoint`'s closure — no new event subscriptions, no new global state.
- Counting the boundary `speaking → listening` (agent finished talking) as the increment point matches the spec's "completed user turn" wording in FR-209: a turn is complete only after the agent has finished its reply.
- The injected instruction asks the LLM to ask the user the FR-210 question — it does not forcibly speak it. This preserves the LLM's natural phrasing latitude (FR-210 says "or equivalent wording") and avoids the robot-feel of a hardcoded `session.say()`.

**Alternatives considered**:
- *Forcibly speak via `session.say("Would you like to order something from the menu?")`*: rejected. Bypasses the LLM, robotic, and Phase 1's `say()` is reserved for the framework-known control phrases (greeting, silence reprompt, goodbye). Adding a fourth `say()` purpose blurs that boundary.
- *Mutate the system prompt in place to include a re-prompt directive*: rejected. The mutation persists across turns; would require careful undo logic to avoid permanent steering. Brittle.
- *Append a synthetic user message ("[system: please re-prompt]") to the chat history*: rejected. Pollutes the transcript that the frontend renders.
- *Increment the counter on every `user_input_transcribed` event regardless of agent reply state*: rejected. Could double-count if the user makes two short utterances inside one agent turn boundary; the spec says "completed user turn", which is the turn boundary, not raw STT segments.

**Implementation notes**:
- The `agent_state_changed` event already exists in Phase 1's `entrypoint`. The Phase 2 change is to inspect `previous_state` / `new_state` for the `speaking → listening` transition specifically.
- A "did a progressing tool fire this turn" signal is needed at the increment point. Track it as a per-turn boolean reset on each user input transcribed (final, non-empty), set to True inside the `function_tools_executed` handler when relevant, and read at the `speaking → listening` transition.
- If for any reason `session.generate_reply(instructions=...)` is unavailable in the pinned LiveKit Agents version, the fallback is to append a one-line developer-author hint to the next agent reply by passing `chat_ctx.add_message(role="system", content=...)` for one turn. Both approaches are non-mutating one-shots.

---

## R-4: Data channel publish order and shapes for cart and check events

**Decision**:

- All cart-and-check data channel messages are published with `reliable=True`. None are emitted with `lossy` semantics — losing a cart update would let the panel drift out of sync, which is the entire failure mode we're avoiding.
- Topics, payloads, and publish order:

| Topic | Triggered by | Payload | Order constraint |
|---|---|---|---|
| `voice-order.cart` | `add_to_cart` success, `remove_from_cart` success, `place_order` success (after cart clear) | `{"items": [{"name": "Latte", "quantity": 2}, ...], "total_quantity": <int>}` (insertion order; `[]` when empty) | After every state mutation; on `place_order` success, fired BEFORE the `voice-order.check` event so the cart panel empties before the check overlay appears |
| `voice-order.check` | `place_order` success | `{"check_number": <int>, "item_count": <int>, "status": "open"}` | Fired immediately after the cart-cleared `voice-order.cart` event |
| `voice-order.state` | (Conditional fallback per R-1) `agent_state_changed` | `{"state": "<idle|listening|thinking|speaking>"}` | Independent of cart/check ordering |

- Publish-on-failure: a failed `place_order` does NOT emit a cart event (cart was preserved unchanged) and does NOT emit a check event. The frontend infers failure from the absence of a check event combined with the agent's spoken failure line; no separate failure topic is added (keeping the topic count to 3 max).

**Rationale**:
- One topic per concern keeps the frontend's `RoomEvent.DataReceived` switch readable and the contracts in `contracts/data_channel.md` self-evident.
- Reliable delivery is the right choice for state synchronization; the volume is tiny (a handful of messages per session) so reliability cost is negligible.
- Publish-order matters for the post-checkout UX: if the check appeared with the cart still populated, the demo would briefly show "Order placed (check #123)" with a 3-item cart still listed — confusing. Sequencing cart-clear before check guarantees the panel empties first, then the confirmation lights up.

**Alternatives considered**:
- *Single combined topic with a discriminator field*: rejected. Forces a switch on every receive even when the frontend cares about only one shape; couples updates that are conceptually independent.
- *Publish cart deltas instead of the full cart*: rejected. Trickier to keep in sync if a message is dropped, and the cart is small enough (max 10 items) that full snapshots are well under any payload limit. Snapshots also let the frontend reset cleanly on reconnect.
- *Lossy delivery for cart updates*: rejected. Even one lost mutation would silently mis-state the cart; reliability is cheap insurance.

**Implementation notes**:
- The publish call is already an established pattern in Phase 1 (`local_participant.publish_data(...)`). Phase 2 adds a small helper in `agent/cart.py` (`Cart.to_json()`) so the agent doesn't manually shape the payload at every call site.
- The cart event fires from inside the tool methods, after cart mutation succeeds and before the tool returns to the LLM. This guarantees the frontend updates are ordered consistent with the LLM's view of the cart.
