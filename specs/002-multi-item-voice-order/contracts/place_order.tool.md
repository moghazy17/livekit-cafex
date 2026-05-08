# Tool Contract: `place_order` (Phase 2 — cart-based)

**Date**: 2026-05-08
**Plan**: [../plan.md](../plan.md) | **Spec**: [../spec.md](../spec.md) | **Data model**: [../data-model.md](../data-model.md)

**Replaces**: Phase 1's `place_order(menu_item_name)` contract at `specs/001-voice-drink-order/contracts/place_order.tool.md`. The Phase 1 contract is historical from 2026-05-08 onward.

## Purpose

Finalize the cart by sending all current cart items to the Simphony POS as one open check (FR-205). This is the **only** path from a customer utterance to a real check number, per Constitution III.

## Function-tool schema (Gemini function-calling shape)

```json
{
  "name": "place_order",
  "description": "Place the customer's order with the kitchen. Sends all items currently in the cart to the POS as one check. Only call this when the user has clearly indicated they are done ordering — phrases like 'that's it', 'that's all', 'checkout', 'done', 'place the order'. Do NOT call this if the cart is empty.",
  "parameters": {
    "type": "object",
    "properties": {},
    "required": []
  }
}
```

No input parameters. The cart state is the implicit input.

## Behavior

1. **Empty-cart guard**: if `cart.is_empty()`, return `{"error": "Cart is empty"}` immediately. No POS call.
2. **Build POS payload**: convert `cart.to_payload_items()` (a list of `(canonical_name, quantity)`) to a list of `(menu_item_id, quantity)` by calling `menu.find_item(name)` for each. By the cart's invariant C-1, every name resolves; if any does not (defensive — would indicate a bug elsewhere), raise `RuntimeError` (the agent's outer error wrapping converts this to `{"error": "Internal cart inconsistency"}`).
3. **Call POS**: `await pos_client.create_check(items)` where `items: list[tuple[int, int]]`. The client:
   - Generates ONE fresh UUID v4 idempotency id (Constitution VI).
   - Builds the `menuItems` array with one entry per tuple, each `{"menuItemId": id, "quantity": qty}`.
   - POSTs to `/checks` with the existing fixed POS contract headers and body shape (see `pos.simphony.md`).
   - Handles 401 with one transparent token refresh and one retry, all inside the 5-second budget (Constitution VII, Phase 1 FR-029). The retry generates a fresh idempotency id (Constitution VI).
4. **Branch on POS result**:
   - **Success** (2xx with valid `header.checkNumber`): clear the cart (`cart._items = OrderedDict()`); publish `voice-order.cart` (now empty); publish `voice-order.check` with `{check_number, item_count, status}`; return `{"check_number": <int>, "item_count": <int>, "status": "open"}`.
   - **Failure** (any non-2xx, transport error, or > 5s timeout, including the post-401-refresh retry case): preserve the cart unchanged; do NOT publish data-channel events; return `{"error": "POS request failed"}`. The session-level rail's `pos_failure_count` increments via the existing `function_tools_executed` handler in `entrypoint`.
5. **Reset no-progress counter** on success (Phase 2 rail behavior). On failure, the counter does NOT reset — but in practice the session is already on the FR-024a path, which ends after one more failure, so the counter is moot.

`item_count` in the success return is the **sum of quantities** across all cart entries — i.e., what the agent speaks as "[count] item(s)" in FR-206. This is read from `cart.total_quantity()` BEFORE the cart is cleared.

## Inputs

None.

## Success return

```json
{
  "check_number": 12345,
  "item_count": 3,
  "status": "open"
}
```

Followed by:
1. A `voice-order.cart` data-channel event with `{"items": [], "total_quantity": 0}`.
2. A `voice-order.check` data-channel event with the same `{check_number, item_count, status}`.

The publish order matters — cart-cleared first, then check, so the frontend panel empties before the check confirmation overlay renders.

## Error returns

| Condition | Return | Cart state | Phase 2 rail effects |
|---|---|---|---|
| Cart empty when called | `{"error": "Cart is empty"}` | Unchanged (still empty) | No POS call. No data-channel events. The system prompt's rule 8 means this should never happen on a well-prompted model — the LLM is supposed to refuse to call `place_order` on an empty cart. The error is a defensive guardrail. |
| POS non-2xx, transport error, or timeout (any failure including post-401-refresh-retry failure) | `{"error": "POS request failed"}` | **Preserved** | `pos_failure_count` increments. On second failure, session ends per Phase 1 FR-024a. Cart is preserved across the retry so a successful retry sends the same items. |
| Internal cart inconsistency (canonical name not in `menu`) | `{"error": "Internal cart inconsistency"}` | Unchanged | Should not occur; logged as `error` level. |

## Side effects

- On success: mutates `cart` (cleared); publishes two data-channel events; sets `close_on_next_reply = True` and `close_reason = "order complete"` via the existing `function_tools_executed` handler so the session ends after the confirmation line plays.
- On failure: increments `pos_failure_count`; if `pos_failure_count >= 2`, sets `close_on_next_reply = True` for end-of-conversation after the failure line plays.
- Cart is **NEVER** spoken about by this tool — it returns structured data; the LLM speaks the FR-206 confirmation line based on the return value.

## Examples

**Three-item cart, success**:
```text
Cart state: [{"name": "Latte", "quantity": 2}, {"name": "Espresso", "quantity": 1}]
LLM input:    place_order()
POS POST:     menuItems=[{menuItemId: 20000004, quantity: 2}, {menuItemId: 20000001, quantity: 1}]
              with one fresh UUID v4 idempotency id
POS response: 200 OK, header.checkNumber=12345, status=open
LLM return:   {"check_number": 12345, "item_count": 3, "status": "open"}
Cart after:   []
Frontend:     voice-order.cart {items:[], total_quantity:0}, then
              voice-order.check {check_number:12345, item_count:3, status:"open"}
LLM speaks:   "Your order is in. Your check number is 12345. That's 3 items. Thank you."
Session:     ends after confirmation playout.
```

**Single-item cart, success**:
```text
Cart state: [{"name": "Cappuccino", "quantity": 1}]
LLM input:    place_order()
LLM return:   {"check_number": 12346, "item_count": 1, "status": "open"}
LLM speaks:   "Your order is in. Your check number is 12346. That's 1 item. Thank you."
```

**Empty cart**:
```text
Cart state: []
LLM input:    place_order()
LLM return:   {"error": "Cart is empty"}
LLM speaks:   "Your cart is empty — what would you like to order?"
Session:     continues.
```

**POS failure, first attempt (FR-024a path begins)**:
```text
Cart state: [{"name": "Latte", "quantity": 2}]
LLM input:    place_order()
POS POST:     (5xx, transport error, or timeout)
LLM return:   {"error": "POS request failed"}
Cart after:   [{"name": "Latte", "quantity": 2}]   ← preserved
pos_failure_count: 1
LLM speaks:   "I'm sorry, I couldn't reach the kitchen system. Please try again in a moment."
Session:     stays listening; next checkout phrase will retry.
```

**POS failure, second attempt (session ends per FR-024a)**:
```text
Cart state: [{"name": "Latte", "quantity": 2}]   ← still preserved
LLM input:    place_order()
POS POST:     (still failing)
LLM return:   {"error": "POS request failed"}
pos_failure_count: 2 → close_on_next_reply = True
LLM speaks:   "I'm sorry, I couldn't reach the kitchen system. Please try again in a moment."
              (followed by the framework-driven goodbye and session close)
Cart:         discarded with the session.
```

**Cart preserved across retry, then success**:
```text
Cart state: [{"name": "Latte", "quantity": 2}]
LLM input:    place_order()              → {"error": "POS request failed"}
              (POS recovers in the meantime)
LLM input:    place_order()              → {"check_number": 12347, "item_count": 2, "status": "open"}
              (uses a FRESH idempotency id; the prior attempt's id is NOT reused — Constitution VI)
LLM speaks:   "Your order is in. Your check number is 12347. That's 2 items. Thank you."
```

## Constitutional anchors

- **Constitution III** (Tool-Calling = Only Path to Order): this is the only tool that contacts the POS. All cart-shaping tools are local-only.
- **Constitution VI** (Idempotency): every POST gets a fresh UUID v4. The cart contents do not influence the id. The retry path also gets a fresh id — consistent with Phase 1.
- **Constitution VII** (Bearer Token Lifecycle): inherited verbatim. The 401-refresh path inside `pos_client.create_check` is unchanged.
- **Constitution XII** (Honesty about Scope): the FR-206 wording the LLM speaks references the open check (not payment received).
