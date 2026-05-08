# Tool Contract: `add_to_cart`

**Date**: 2026-05-08
**Plan**: [../plan.md](../plan.md) | **Spec**: [../spec.md](../spec.md) | **Data model**: [../data-model.md](../data-model.md)

## Purpose

Add `quantity` of one canonical drink to the per-session cart. Merges with any existing entry of the same canonical name. Performs no POS calls.

## Function-tool schema (Gemini function-calling shape)

```json
{
  "name": "add_to_cart",
  "description": "Add a drink from the menu to the customer's cart. Use this each time the user names a drink. Quantity must be 1-5 per call; for more than 5 of one drink, ask the user to confirm and split the request into multiple calls. Do not call this for off-menu items.",
  "parameters": {
    "type": "object",
    "properties": {
      "menu_item_name": {
        "type": "string",
        "description": "The canonical menu item name (e.g. 'Latte', 'Iced Latte', 'Spanish Latte'). Must exactly match one of the 12 names in the menu list."
      },
      "quantity": {
        "type": "integer",
        "description": "How many of this drink to add. Integer between 1 and 5 inclusive. Default to 1 when the user does not specify a number.",
        "minimum": 1,
        "maximum": 5
      }
    },
    "required": ["menu_item_name", "quantity"]
  }
}
```

## Behavior

1. **Canonical-name lookup**: call `menu.find_item(menu_item_name)`. If it returns `None`, return `{"error": "Item not on menu"}` immediately. No POS call. No cart mutation.
2. **Quantity validation**: if `quantity < 1` or `quantity > 5`, return `{"error": "Quantity must be 1-5 per call. For larger amounts, split into multiple calls."}`.
3. **Cap check**: if `cart.total_quantity() + quantity > 10`, return `{"error": "Cart cap reached. Maximum 10 items total. Currently <N> in cart; adding <quantity> would exceed the cap. Suggest checking out, or add fewer."}` where `<N>` is the current total. The error message MUST give the model enough context to choose between offering a partial fill (`10 - <N>` items if positive) and steering to checkout.
4. **Mutate**: `cart.add(canonical_name, quantity)`. The cart's invariants C-1 through C-5 hold (see data-model.md).
5. **Publish**: `local_participant.publish_data(cart.to_json(), reliable=True, topic="voice-order.cart")` so the frontend cart panel updates.
6. **Reset no-progress counter**: progressing tool fired this turn — the session-level rail tracks this via the `function_tools_executed` event handler in `entrypoint`.
7. **Return**: `{"cart": [{"name": "...", "quantity": <int>}, ...], "total_quantity": <int>}`. Same shape as `get_cart`'s success return for LLM convenience.

## Inputs

| Field | Type | Required | Validation |
|---|---|---|---|
| `menu_item_name` | string | yes | Must be a canonical name on the 12-item menu (case-insensitive match via `menu.find_item`). Aliases like `"expresso"` or `"ice latte"` are NOT accepted by the tool — the LLM is responsible for normalizing them via the system prompt's matching rules before calling. |
| `quantity` | integer | yes | `1 <= quantity <= 5`. |

## Success return

```json
{
  "cart": [
    {"name": "Latte", "quantity": 2},
    {"name": "Espresso", "quantity": 1}
  ],
  "total_quantity": 3
}
```

Insertion order preserved.

## Error returns

| Condition | Return |
|---|---|
| `menu_item_name` not on menu | `{"error": "Item not on menu"}` |
| `quantity` out of `[1, 5]` | `{"error": "Quantity must be 1-5 per call. For larger amounts, split into multiple calls."}` |
| Cart cap would be exceeded | `{"error": "Cart cap reached. Maximum 10 items total. Currently <N> in cart; adding <quantity> would exceed the cap."}` |

The LLM is expected to translate these errors into user-facing speech per the system prompt's rules (e.g., the cap error becomes a brief "you're already at 8 items — would you like to check out?").

## Side effects

- Mutates `SocialCoffeeAgent.self._cart`.
- Publishes one `voice-order.cart` data-channel event.
- Resets the no-progress turn counter (via the session-level rail's `function_tools_executed` listener).

## Examples

**Single item, default quantity**:
```text
LLM input:    add_to_cart(menu_item_name="Latte", quantity=1)
LLM return:   {"cart": [{"name": "Latte", "quantity": 1}], "total_quantity": 1}
Frontend:     cart panel renders "Latte × 1"
```

**Multiple items, two calls**:
```text
LLM input:    add_to_cart(menu_item_name="Latte", quantity=2)
LLM return:   {"cart": [{"name": "Latte", "quantity": 2}], "total_quantity": 2}
LLM input:    add_to_cart(menu_item_name="Espresso", quantity=1)
LLM return:   {"cart": [{"name": "Latte", "quantity": 2}, {"name": "Espresso", "quantity": 1}], "total_quantity": 3}
```

**Merge with existing**:
```text
Cart state: [{"name": "Latte", "quantity": 1}]
LLM input:    add_to_cart(menu_item_name="Latte", quantity=1)
LLM return:   {"cart": [{"name": "Latte", "quantity": 2}], "total_quantity": 2}
```

**Cap rejection**:
```text
Cart state: total_quantity=8
LLM input:    add_to_cart(menu_item_name="Cappuccino", quantity=3)
LLM return:   {"error": "Cart cap reached. Maximum 10 items total. Currently 8 in cart; adding 3 would exceed the cap."}
LLM speaks:   "You're at 8 items already — I can fit 2 more, or we can check out now."
```

**Off-menu rejection**:
```text
LLM input:    add_to_cart(menu_item_name="Hot Chocolate", quantity=1)
LLM return:   {"error": "Item not on menu"}
LLM speaks:   "We don't have hot chocolate today. Would you like a Cappuccino or a Latte instead?"
```
