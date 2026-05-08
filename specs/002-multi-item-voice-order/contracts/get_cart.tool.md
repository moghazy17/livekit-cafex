# Tool Contract: `get_cart`

**Date**: 2026-05-08
**Plan**: [../plan.md](../plan.md) | **Spec**: [../spec.md](../spec.md) | **Data model**: [../data-model.md](../data-model.md)

## Purpose

Return the current per-session cart so the LLM can read it back to the user without hallucinating items or quantities (FR-203). Performs no mutations and no POS calls.

## Function-tool schema (Gemini function-calling shape)

```json
{
  "name": "get_cart",
  "description": "Return the current cart contents. Call this whenever the user asks what they've ordered so far ('what do I have?', 'what's in my order?', 'read me back the cart', 'what did I order?'). Always call this — never recite the cart from memory.",
  "parameters": {
    "type": "object",
    "properties": {},
    "required": []
  }
}
```

No input parameters.

## Behavior

1. Read `cart.to_json()` (data-model.md spec).
2. Return it directly.

This tool never errors and never mutates state. It does NOT publish a `voice-order.cart` data-channel event — the frontend already has the latest cart from the most recent mutation event, and `get_cart` is purely informational for the LLM.

## Inputs

None.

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

Empty cart:

```json
{"cart": [], "total_quantity": 0}
```

Insertion order preserved.

## Error returns

None. The tool always succeeds.

## Side effects

None. Crucially, calling `get_cart` does NOT reset the no-progress turn counter (FR-209) — it's an informational tool, not a progressing one. This is enforced at the session-level rail's `function_tools_executed` handler, which checks the executed tool name against `{add_to_cart, remove_from_cart, place_order}` only.

## Examples

**Mid-cart**:
```text
Cart state: [{"name": "Iced Latte", "quantity": 2}, {"name": "Cappuccino", "quantity": 1}]
LLM input:    get_cart()
LLM return:   {"cart": [{"name": "Iced Latte", "quantity": 2}, {"name": "Cappuccino", "quantity": 1}], "total_quantity": 3}
LLM speaks:   "You have two iced lattes and a cappuccino — three drinks. Anything else?"
```

**Empty cart**:
```text
LLM input:    get_cart()
LLM return:   {"cart": [], "total_quantity": 0}
LLM speaks:   "Your cart is empty. What would you like to order?"
```
