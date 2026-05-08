# Data Model: Multi-Item Voice Order (Phase 2)

**Date**: 2026-05-08
**Plan**: [plan.md](./plan.md)

This file describes the in-process entities for Phase 2. There is no database, no disk, and no cross-session state — Constitution XI carries verbatim from Phase 1. The only truly persistent record of an order remains the POS-side check.

Phase 2 introduces one new entity (`Cart`) and extends one Phase 1 entity (`Voice Session`). The `Check` entity's *external* shape is unchanged (still a POS check identified by `checkNumber`), but its *internal* composition expands from 1 line to 1–10 lines.

---

## Entity: Cart (NEW)

A per-session, in-memory ordered collection of drink line entries. There is exactly one `Cart` per `Voice Session`, owned by the `SocialCoffeeAgent` instance.

### Fields

| Field | Type | Description |
|---|---|---|
| `_items` | `OrderedDict[str, int]` | Map from canonical menu item name (e.g. `"Latte"`) → positive integer quantity. Insertion order is preserved for read-back stability. Items with `quantity == 0` are removed (never present). |

`_items` is the only state. All other surface (`total_quantity()`, `is_empty()`, `to_payload_items()`, `to_json()`) is derived.

### Invariants

| # | Invariant |
|---|---|
| C-1 | Every key in `_items` is a canonical menu item name returned by `menu.find_item(...)["name"]`. Aliases, lowercase variants, and modifier-stripped phrases are NOT keys — they are normalized away by the calling tool before reaching the cart. |
| C-2 | Every value in `_items` is an integer in `[1, 10]`. (Per-entry quantity ≥ 1; cart-wide cap of 10 means a single entry can be at most 10 if it's the only one.) |
| C-3 | `sum(_items.values()) <= 10` at all times. |
| C-4 | No two keys have the same canonical name. (`OrderedDict` enforces uniqueness; the `add` operation merges by summing into the existing entry.) |
| C-5 | The cart is empty iff `_items` has zero entries. There is no "tombstoned" state. |

Invariants C-1, C-2, C-3, and C-4 are enforced by the `Cart` methods themselves; the agent's tool methods catch the typed errors raised on violation and return structured `{ "error": "..." }` shapes to the LLM.

### Operations

#### `Cart.add(name: str, quantity: int) -> None`

Add `quantity` of `name` to the cart, merging with any existing entry of the same canonical name.

Validation order (each step raises a typed error if it fails; the calling tool catches and translates):
1. `1 <= quantity <= 5` (per-call ceiling per FR-202; raises `CartQuantityError`).
2. `total_quantity() + quantity <= 10` (cart-wide cap per FR-208; raises `CartCapError`). Note: `total_quantity()` here is the cart total *before* this add, regardless of whether `name` is already present — adding `quantity` always pushes the total up by `quantity`.
3. Mutate: if `name` is in `_items`, `_items[name] += quantity`; else `_items[name] = quantity`.

Canonical-name validation is the calling tool's job (the tool consults `menu.find_item` before invoking `add`). `Cart` itself does not import `menu`.

#### `Cart.remove(name: str, quantity: Optional[int] = None) -> None`

Remove `name` from the cart.

- If `quantity is None`: clear the entire entry. Raises `CartItemNotPresentError` if `name` not in `_items`.
- If `quantity` is a positive integer:
  - Raises `CartQuantityError` if `quantity <= 0`.
  - Raises `CartItemNotPresentError` if `name` not in `_items`.
  - Raises `CartQuantityError` if `quantity > _items[name]` (cannot decrement more than what's there).
  - Otherwise: `_items[name] -= quantity`; remove the entry from `_items` if the result is 0.

Invariants C-2 and C-5 hold across both branches.

#### `Cart.total_quantity() -> int`

`sum(_items.values())`. Returns 0 for an empty cart.

#### `Cart.is_empty() -> bool`

`len(_items) == 0`.

#### `Cart.to_payload_items() -> list[tuple[str, int]]`

Returns `[(name, quantity), ...]` in insertion order. Used by `place_order` to feed `pos_client.create_check`.

#### `Cart.to_json() -> dict`

Returns the data-channel payload shape:

```json
{
  "items": [{"name": "Latte", "quantity": 2}, {"name": "Espresso", "quantity": 1}],
  "total_quantity": 3
}
```

Insertion order preserved. Empty cart → `{"items": [], "total_quantity": 0}`.

### Lifecycle

| Event | Effect on the cart |
|---|---|
| Session created (`SocialCoffeeAgent.__init__`) | `Cart()` instantiated, empty. |
| `add_to_cart` tool succeeds | Cart mutated per `add` semantics; data-channel cart event published. |
| `add_to_cart` tool fails (validation) | Cart unchanged; tool returns structured error to LLM; no data-channel event. |
| `remove_from_cart` tool succeeds | Cart mutated per `remove` semantics; data-channel cart event published. |
| `remove_from_cart` tool fails (validation) | Cart unchanged; tool returns structured error to LLM; no data-channel event. |
| `get_cart` tool called | Cart NOT mutated; tool returns `Cart.to_json()` to LLM; **no data-channel event** (the LLM is the only consumer of `get_cart`'s return value, and the frontend already has the latest cart from the most recent mutation event). |
| `place_order` tool succeeds | Cart **cleared** (`_items` reset to empty `OrderedDict`); data-channel cart event published with `[]`; data-channel check event published immediately after. |
| `place_order` tool fails | Cart **preserved** (FR-205 / Edge Cases); no data-channel events; FR-024a retry counter increments. |
| Session closes (any path: silence-end, end-of-conversation, browser disconnect, "New Order" reset) | Cart discarded with the session per Constitution XI. |

### State diagram (cart-level)

```text
                    add ok
        ┌─────────────────────────┐
        │                         │
        ▼                         │
   [empty] ◄──── place_order ────[non-empty]
        │       (clear on success) │  │
        │                          │  │
        │                          │  └─ remove (decrement) ──┐
        │                          │                          │
        │                          └─ remove (clear all of    │
        │                             one entry) ─── if last  │
        │                             entry ──► [empty]       │
        │                                                     │
        └─────────────────────────────────────────────────────┘
                add ok with quantity > 0
```

`get_cart` is a self-loop on either node and is not drawn.

---

## Entity: Voice Session (EXTENDED from Phase 1)

A `Voice Session` is one end-to-end interaction in one LiveKit room with one `SocialCoffeeAgent` instance. Phase 2 adds one cart and three pieces of session-scoped counter state to the existing Phase 1 lifecycle.

### Fields (delta from Phase 1)

Phase 1 fields (carried verbatim):
- `silence_reprompted: bool` — Phase 1 FR-008a
- `silence_enabled: bool`
- `silence_task: asyncio.Task | None`
- `agent_state: str`, `user_state: str`
- `pos_failure_count: int` — Phase 1 FR-024a
- `close_on_next_reply: bool`, `close_reason: str`, `session_closing: bool`

New Phase 2 fields, held in `entrypoint`'s closure (NOT on the agent instance, to keep them adjacent to the existing Phase 1 closure state):

| Field | Type | Initial | Description |
|---|---|---|---|
| `no_progress_turn_count` | `int` | `0` | Number of consecutive completed user→agent turns since the last progressing tool call (FR-209). |
| `no_progress_reprompt_armed` | `bool` | `True` | Whether the FR-210 nudge is eligible to fire on the next qualifying turn. Re-armed only on a progressing tool call. |
| `progressing_tool_fired_this_turn` | `bool` | `False` | Per-turn flag; `True` iff `add_to_cart`, `remove_from_cart`, or `place_order` executed during the current user→agent cycle. Reset to `False` on each new transcribed user input. |

The `Cart` instance lives on `SocialCoffeeAgent.self._cart` (per-instance attribute), not in `entrypoint`'s closure — it's tool-owned state.

### Invariants

| # | Invariant |
|---|---|
| S-1 | If `no_progress_reprompt_armed == False`, the FR-210 nudge has fired and not yet been re-armed by a progressing tool call. |
| S-2 | `no_progress_turn_count` increments at most once per agent reply cycle (the `speaking → listening` boundary). |
| S-3 | A `place_order` success transitions the session toward end-of-conversation: the existing Phase 1 `close_on_next_reply` flag is set, the goodbye-style confirmation plays, and `_close_after_playout` runs. The cart is cleared inside the tool before the closure-state flag is set. |
| S-4 | Two consecutive `place_order` failures (Phase 1 FR-024a) end the session via the existing `pos_failure_count >= 2` branch; the cart is discarded with the session. |
| S-5 | A Phase 1 silence-end (FR-008a) ends the session; the cart is discarded with the session, regardless of contents. |

### Lifecycle additions

The Phase 1 lifecycle (idle → connecting → listening ↔ thinking ↔ speaking → done) is unchanged. Phase 2 adds:

- A `Cart` field initialized at session start, mutated by tool calls, cleared on successful checkout, discarded on session end.
- A no-progress counter that increments on each completed user→agent turn that did not invoke a progressing tool, resets on any progressing-tool execution, and triggers a one-shot re-prompt-instruction injection when it reaches 4.

---

## Entity: Check (EXTENDED from Phase 1)

Externally identified by the POS-assigned `checkNumber`. Status remains `open`. The change vs. Phase 1 is internal: a Check now contains **1–10 line items**, where each line item is a `(menuItemId, quantity)` pair. The check's *count* (number of distinct lines) and *total quantity* (sum of quantities across lines) may differ — e.g., `[(20000004, 2), (20000001, 1)]` is two lines, three total drinks.

### Fields exposed to callers

| Field | Type | Source |
|---|---|---|
| `check_number` | `int` | `header.checkNumber` from POS response |
| `item_count` | `int` | Sum of quantities across all `menuItems` entries (NOT the count of distinct lines) |
| `status` | `str` | `"open"` (only acceptable value; anything else raises `PosRequestError`) |

`item_count` is the value spoken to the user in FR-206 ("That's [count] item(s)"). It's deliberately the *summed quantity* — saying "3 items" for two lines of qty 2+1 is what users intuit.

### Invariants

| # | Invariant |
|---|---|
| K-1 | Every `Check` is created via exactly one `POST /checks` call with a fresh idempotency UUID v4 — including the 401-refresh retry case (Constitution VI, Phase 1 FR-019). |
| K-2 | A `Check` is never spoken into existence — it exists only after the POS returns a 2xx with a populated `header.checkNumber` (Constitution III). |
| K-3 | The `menuItems` array sent in the POST contains 1 to 10 entries; each entry has `menuItemId: int` and `quantity: int (1–5)`. The sum of quantities is ≤ 10. |
| K-4 | Each entry in `menuItems` represents one *distinct* canonical menu name from the cart. Duplicate `menuItemId` values are NOT emitted; multiplicity is expressed via the `quantity` field (FR-205). |

### Lifecycle

| Event | State |
|---|---|
| Cart non-empty + `place_order` invoked | POS POST with all cart items in `menuItems` |
| POS returns 2xx with valid `checkNumber` | Check exists; cart cleared; data-channel `voice-order.cart` (empty) and `voice-order.check` events fire |
| POS returns non-2xx, transport error, or > 5s | No Check is created; cart preserved; FR-024a retry counter increments |
| Session ends with cart non-empty | No Check is created (cart is discarded; no auto-checkout) |

---

## Cross-entity consistency

- **Cart ↔ Check**: At the instant the POS POST is sent, `Cart.to_payload_items()` is the source of truth. After a 2xx response, the Check is "what was sent and accepted"; the Cart is cleared. There is a brief window during the `httpx` round-trip where both the Cart (still populated) and the in-flight Check exist; they diverge only on a successful response (cart clears) or stay aligned on failure (cart preserved, Check absent).
- **Cart ↔ Frontend**: After every cart mutation, the frontend cart panel is updated via `voice-order.cart`. The panel's rendered state is the most recent payload received; on reconnect or session start it defaults to empty.
- **Voice Session ↔ Cart**: The Cart's existence is co-terminous with the Session. There is no "cart resumption" across sessions — Constitution XI.
- **Voice Session ↔ Check**: A Session produces 0 or 1 successful Checks. (The Phase 1 FR-024a retry path means there can be 1 or 2 *attempted* `place_order` calls, but at most 1 succeeds — and on retry, even if the original call had succeeded server-side and the response was lost, the new call gets a fresh idempotency id and POS deduplication is the only guard against duplicates. This is the same exposure as Phase 1; it's not new in Phase 2.)
