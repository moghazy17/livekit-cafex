# Data Channel Contract: Frontend ↔ Agent

**Date**: 2026-05-08
**Plan**: [../plan.md](../plan.md) | **Spec**: [../spec.md](../spec.md) | **Research**: [../research.md](../research.md) §R-1, §R-4

This file defines every data-channel message that flows from the agent to the browser in Phase 2. Messages flow only one way (agent → browser); the browser never sends data-channel messages back.

All messages are published with `reliable=True`. None are lossy. All payloads are UTF-8 JSON, no surrounding whitespace.

## Topics

### `voice-order.cart` (NEW in Phase 2)

**Triggered by**:
- `add_to_cart` tool success
- `remove_from_cart` tool success
- `place_order` tool success — published BEFORE `voice-order.check` so the cart panel empties before the check overlay appears (research §R-4)

**Payload**:

```json
{
  "items": [{"name": "Latte", "quantity": 2}, {"name": "Espresso", "quantity": 1}],
  "total_quantity": 3
}
```

| Field | Type | Notes |
|---|---|---|
| `items` | array of `{name, quantity}` | Cart entries in insertion order. Empty array `[]` for an empty cart. Each `name` is a canonical menu item name; each `quantity` is a positive integer. |
| `total_quantity` | integer | Sum of `items[].quantity`. `0` when `items == []`. |

The frontend re-renders the cart panel from this payload — it MUST treat each cart event as a full snapshot, not a delta.

### `voice-order.check` (CARRIED from Phase 1, with one new field)

**Triggered by**: `place_order` tool success only. Fired immediately after the `voice-order.cart` (cleared) event.

**Payload (Phase 2)**:

```json
{
  "check_number": 12345,
  "item_count": 3,
  "status": "open"
}
```

| Field | Type | Notes |
|---|---|---|
| `check_number` | integer | The real `header.checkNumber` from the POS. Never fabricated (Constitution III). |
| `item_count` | integer | **NEW in Phase 2.** Sum of quantities across the placed cart's items. The frontend renders "[count] item" / "[count] items" using English pluralization. |
| `status` | string | Always `"open"`. |

**Phase 1 comparison**: Phase 1's payload had `check_number` and `status`. Phase 2 adds `item_count`. Old browser code that ignores `item_count` will continue to render the check number correctly — backwards compatible at the wire level.

### `voice-order.state` (CONDITIONAL fallback per research §R-1)

**Triggered by**: agent state transitions (`agent_state_changed` → one of `idle | listening | thinking | speaking`).

**Payload**:

```json
{"state": "thinking"}
```

| Field | Type | Notes |
|---|---|---|
| `state` | string | One of `"idle"`, `"listening"`, `"thinking"`, `"speaking"`. |

**Use only if** the LiveKit participant-attributes mechanism (`lk.agent.state` on the agent participant, observed via `RoomEvent.ParticipantAttributesChanged`) is unreliable in our pinned `livekit-client` version. Per research §R-1, the participant-attributes path is the primary signal source; this topic is a fallback.

The frontend implements both signal sources. For each state change, it uses whichever signal arrives first; subsequent duplicate signals are no-ops because `setStatusFromAttribute(state)` is idempotent.

## Publish ordering

Within a single `place_order` success, the publish order is:

1. `voice-order.cart` with `items: [], total_quantity: 0` (cart cleared)
2. `voice-order.check` with `{check_number, item_count, status}` (check placed)

Because both are reliable on the same data channel from the same publisher, the order is preserved on the receiving side.

For all other events (`add_to_cart` success, `remove_from_cart` success), only `voice-order.cart` fires — no check event.

For `place_order` *failure* (any error path), NEITHER event fires. The cart is preserved; the frontend cart panel is unchanged. The failure is communicated to the user only by the agent's spoken FR-024 line and the absence of a check overlay. There is intentionally no `voice-order.error` topic — keeping topic count to ≤ 3 (research §R-4).

## Frontend handling

```javascript
// Pseudocode — actual implementation in web/app.js

room.on(RoomEvent.DataReceived, (payload, participant, kind, topic) => {
  const text = new TextDecoder().decode(payload);
  const data = JSON.parse(text);

  if (topic === "voice-order.cart") {
    renderCart(data.items, data.total_quantity);
  } else if (topic === "voice-order.check") {
    renderCheckConfirmation(data.check_number, data.item_count);
    showNewOrderButton();
    setStatus("done");
  } else if (topic === "voice-order.state") {
    setStatusFromAttribute(data.state);   // fallback path
  }
});

room.on(RoomEvent.ParticipantAttributesChanged, (changed, participant) => {
  if (participant.isAgent && "lk.agent.state" in changed) {
    setStatusFromAttribute(changed["lk.agent.state"]);   // primary path
  }
});
```

The four UI states map directly:

| Attribute / topic value | UI state |
|---|---|
| `"initializing"` | `idle` |
| `"listening"` | `listening` |
| `"thinking"` | `thinking` |
| `"speaking"` | `speaking` |
| any other value | `idle` (defensive) |

## Reconnect / replay

- LiveKit data channels do NOT replay missed messages on reconnect. If the browser disconnects and reconnects, it will not see prior `voice-order.cart` events.
- Phase 2's posture: on a fresh "Start Order" click, the page is reset (cart panel cleared, check overlay hidden, state → `idle`), and the new session starts with an empty server-side cart anyway. Reconnect-mid-session is not in scope for Phase 2 — it would require persisting the cart across sessions, which Constitution XI forbids.

## Wire format constraints

- All payloads are valid JSON (UTF-8). No JSON5, no comments, no trailing commas.
- `JSON.stringify` on the agent side and `JSON.parse` on the browser side are the only serialization steps.
- The `topic` field on the LiveKit `publish_data` call MUST be the exact strings `"voice-order.cart"`, `"voice-order.check"`, `"voice-order.state"`. No prefixes, no versions in the topic name (the topics are unversioned for the demo lifetime; Phase 2 doesn't break Phase 1 because `voice-order.check`'s extra field is additive).
