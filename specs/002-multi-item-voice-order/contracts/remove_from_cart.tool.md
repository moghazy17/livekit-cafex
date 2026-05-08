# Tool Contract: `remove_from_cart`

**Date**: 2026-05-08
**Plan**: [../plan.md](../plan.md) | **Spec**: [../spec.md](../spec.md) | **Data model**: [../data-model.md](../data-model.md)

## Purpose

Remove a drink from the per-session cart — either decrement by a specific amount or clear the entire entry. Performs no POS calls. The decrement-aware signature was chosen during `/speckit-clarify` Q1 (see `../spec.md` § Clarifications).

## Function-tool schema (Gemini function-calling shape)

```json
{
  "name": "remove_from_cart",
  "description": "Remove a drink from the customer's cart. If the user said 'remove a latte' or 'remove two lattes', pass quantity=1 or quantity=2 to decrement. If the user said 'remove the latte' or 'remove the lattes' (no number, or definite article), omit quantity to clear that drink entirely.",
  "parameters": {
    "type": "object",
    "properties": {
      "menu_item_name": {
        "type": "string",
        "description": "The canonical menu item name to remove (e.g. 'Latte', 'Iced Latte'). Must exactly match one of the 12 names in the menu list."
      },
      "quantity": {
        "type": "integer",
        "description": "How many to decrement. Optional. Omit (or pass null) to clear the entire entry. When provided, must be a positive integer no greater than the current entry's quantity.",
        "minimum": 1
      }
    },
    "required": ["menu_item_name"]
  }
}
```

`quantity` is optional. The framework MAY pass it as `null` or omit the field; both are equivalent and indicate a clear-all operation on that entry.

## Behavior

1. **Canonical-name lookup**: call `menu.find_item(menu_item_name)`. If `None`, return `{"error": "Item not on menu"}`.
2. **Cart presence check**: if the canonical name is not a key in `cart._items`, return `{"error": "Item not in cart"}`.
3. **Branch on `quantity`**:
   - `quantity is None` (or omitted): `cart.remove(canonical_name, None)` — clears the entire entry.
   - `quantity` provided:
     - If `quantity < 1`: return `{"error": "Quantity must be a positive integer."}`.
     - If `quantity > cart._items[canonical_name]`: return `{"error": "Cannot remove <quantity>; only <current> in cart."}` where `<current>` is the existing entry's quantity.
     - Otherwise: `cart.remove(canonical_name, quantity)` — decrements by that amount, removing the entry if it reaches 0.
4. **Publish**: `local_participant.publish_data(cart.to_json(), reliable=True, topic="voice-order.cart")`.
5. **Reset no-progress counter**: progressing tool fired this turn — handled by the session-level rail.
6. **Return**: `{"cart": [...], "total_quantity": <int>}` reflecting the post-removal state.

## Inputs

| Field | Type | Required | Validation |
|---|---|---|---|
| `menu_item_name` | string | yes | Must be a canonical name on the 12-item menu. |
| `quantity` | integer or null | no | When present, `quantity >= 1` AND `quantity <= cart._items[menu_item_name]`. When absent or `null`, the entire entry is cleared. |

## Success return

```json
{
  "cart": [{"name": "Latte", "quantity": 1}],
  "total_quantity": 1
}
```

If the cart becomes empty after the removal:

```json
{"cart": [], "total_quantity": 0}
```

## Error returns

| Condition | Return |
|---|---|
| `menu_item_name` not on menu | `{"error": "Item not on menu"}` |
| `menu_item_name` not in cart | `{"error": "Item not in cart"}` |
| `quantity` provided and `< 1` | `{"error": "Quantity must be a positive integer."}` |
| `quantity` provided and `>` current entry | `{"error": "Cannot remove <quantity>; only <current> in cart."}` |

The "not in cart" error MUST be translated by the LLM into a friendly read-back per FR-204 ("That's not in your cart — you have a Latte and an Espresso right now.") rather than an apology.

## Side effects

- Mutates `SocialCoffeeAgent.self._cart` (only on success).
- Publishes one `voice-order.cart` data-channel event (only on success).
- Resets the no-progress turn counter (only on success).

## Examples

**Decrement one**:
```text
Cart state: [{"name": "Latte", "quantity": 2}, {"name": "Espresso", "quantity": 1}]
LLM input:    remove_from_cart(menu_item_name="Latte", quantity=1)
LLM return:   {"cart": [{"name": "Latte", "quantity": 1}, {"name": "Espresso", "quantity": 1}], "total_quantity": 2}
```

**Decrement multiple**:
```text
Cart state: [{"name": "Cappuccino", "quantity": 3}]
LLM input:    remove_from_cart(menu_item_name="Cappuccino", quantity=2)
LLM return:   {"cart": [{"name": "Cappuccino", "quantity": 1}], "total_quantity": 1}
```

**Clear entry**:
```text
Cart state: [{"name": "Latte", "quantity": 2}, {"name": "Espresso", "quantity": 1}]
LLM input:    remove_from_cart(menu_item_name="Latte")              ← no quantity
LLM return:   {"cart": [{"name": "Espresso", "quantity": 1}], "total_quantity": 1}
```

**Decrement to zero**:
```text
Cart state: [{"name": "Latte", "quantity": 1}]
LLM input:    remove_from_cart(menu_item_name="Latte", quantity=1)
LLM return:   {"cart": [], "total_quantity": 0}                     ← entry removed
```

**Not in cart**:
```text
Cart state: [{"name": "Latte", "quantity": 1}]
LLM input:    remove_from_cart(menu_item_name="Espresso", quantity=1)
LLM return:   {"error": "Item not in cart"}
LLM speaks:   "There's no espresso in your cart — you have a Latte. Want me to remove the Latte instead?"
```

**Quantity exceeds current**:
```text
Cart state: [{"name": "Latte", "quantity": 1}]
LLM input:    remove_from_cart(menu_item_name="Latte", quantity=2)
LLM return:   {"error": "Cannot remove 2; only 1 in cart."}
LLM speaks:   "You only have one Latte. Want me to remove it?"
```
