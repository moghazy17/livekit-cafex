# POS Contract Delta: Simphony `/checks` for Multi-Item

**Date**: 2026-05-08
**Plan**: [../plan.md](../plan.md) | **Inherits from**: [../../001-voice-drink-order/contracts/pos.simphony.md](../../001-voice-drink-order/contracts/pos.simphony.md)

This file documents only what changes from Phase 1's POS contract. Everything not mentioned here is unchanged: base URL, auth flow (`POST /oauth2/token`), header values (`Simphony-OrgShortName`, `Simphony-LocRef`, `Simphony-RvcRef`), the lazy 401 refresh + single retry path, the 5-second timeout, the fixed `header` body fields (`locRef`, `rvcRef`, `orgShortName`, `orderTypeRef`, `orderChannelRef`, `checkEmployeeRef`, `tableGroupNumber`, `status: "open"`, `language: "en-US"`, `guestCount: 0`, `isTrainingCheck: false`), the fixed `tenders` body field (`tenderId: <env>`, `amount: 1`), and the response parsing (`header.checkNumber` is the only field surfaced).

Constitution VI (idempotency) and Constitution VII (token lifecycle) carry over without modification.

## What changes: `menuItems` shape

**Phase 1**:

```json
"menuItems": [{"quantity": 1, "menuItemId": 20000004}]
```

— exactly one entry, always `quantity: 1`.

**Phase 2**:

```json
"menuItems": [
  {"quantity": 2, "menuItemId": 20000004},
  {"quantity": 1, "menuItemId": 20000001}
]
```

— 1 to 10 entries, each carrying its own `quantity`. The sum of `quantity` across entries is ≤ 10.

### Rules

| # | Rule |
|---|---|
| P-1 | The `menuItems` array MUST have at least 1 entry. (`place_order` rejects empty carts before this point.) |
| P-2 | The `menuItems` array MUST have at most 10 entries — but in practice fewer, since each entry's `quantity` is ≥ 1 and the cart-wide cap is 10 total quantity. The maximum number of distinct entries is 10 (each `quantity == 1`). |
| P-3 | Each entry's `menuItemId` MUST be one of the 12 canonical IDs from `agent/menu.py`. The duplicate POS id `20000013` (mislabeled "Flat White") is NEVER sent — Phase 1 FR-014 carries over. |
| P-4 | Each entry's `quantity` MUST be in `[1, 5]`. (Per `add_to_cart`'s per-call ceiling. Quantities greater than 5 are split into multiple cart entries with the same canonical name? No — they are *prevented* at add time and the LLM is asked to confirm/split. The cart never holds a single entry with `quantity > 5` because `add_to_cart` rejects such inputs and the user-confirmed split goes into either the same entry summed up to 10 OR multiple progressing add calls. Wait — see clarification below.) |
| P-5 | No two entries in `menuItems` have the same `menuItemId`. Multiplicity is expressed via the `quantity` field (FR-205). The `Cart` invariant C-4 enforces this on the agent side. |
| P-6 | The `idempotencyId` is a fresh UUID v4 generated INSIDE `pos_client.create_check` for each call (Phase 1 FR-019, Constitution VI). It is independent of the `menuItems` content — two POSTs of the same cart get different idempotency ids. The retry-after-401 case gets yet another fresh id (Constitution VII). |

**Clarification on P-4 and `Cart` invariants**: the `Cart` data model says `quantity` per entry is in `[1, 10]` (data-model.md C-2). The `add_to_cart` *call* is restricted to `[1, 5]` per call. So a single `Cart` entry can grow above 5 only via repeated merges — for example, `add_to_cart("Latte", 5)` then `add_to_cart("Latte", 2)` yields `Latte × 7`. That entry is sent as one `menuItems` element with `quantity: 7`. P-4 above is incorrect as written; the correct statement is:

| # | Rule (corrected) |
|---|---|
| P-4 | Each entry's `quantity` MUST be in `[1, 10]`. The per-call ceiling of 5 is an `add_to_cart`-tool concern, not a POS-shape concern. |

The cart-wide cap of 10 still bounds the sum.

## What changes: `pos_client.create_check` signature

**Phase 1**:

```python
async def create_check(menu_item_id: int) -> dict[str, Any]:
    """Create one open POS check for a single menu item."""
```

**Phase 2**:

```python
async def create_check(items: list[tuple[int, int]]) -> dict[str, Any]:
    """Create one open POS check for one or more menu items.
    Each tuple is (menu_item_id, quantity), quantity in [1, 10].
    The list MUST be non-empty and contain no duplicate menu_item_id.
    Returns {"check_number": int, "item_count": int, "status": "open"} on success.
    Raises PosRequestError on any failure (non-2xx, transport, timeout).
    """
```

### Behavioral preservation

- The `try` block in `create_check` is structurally unchanged: same `asyncio.timeout(5.0)`, same `httpx.AsyncClient`, same 401 → refresh → retry pattern.
- `_post_check` now takes the same `items` list (or rather, `_check_body` does) and passes through to `client.post`. The idempotency id is still generated once per `_post_check` call (so two calls — original + retry — get two ids, never reused).
- The 401-refresh retry uses the SAME `items` list and a FRESH idempotency id. This is the explicit Phase 1 invariant carried forward.

### `_check_body` change

**Phase 1**:

```python
def _check_body(menu_item_id: int, idempotency_id: str) -> dict[str, Any]:
    ...
    return {
        "header": {...},
        "menuItems": [{"quantity": 1, "menuItemId": menu_item_id}],
        "tenders": [...]
    }
```

**Phase 2**:

```python
def _check_body(items: list[tuple[int, int]], idempotency_id: str) -> dict[str, Any]:
    ...
    return {
        "header": {...},
        "menuItems": [{"quantity": qty, "menuItemId": mid} for mid, qty in items],
        "tenders": [...]
    }
```

Header and tenders are unchanged — including `tenders[0].amount = 1`. The test POS environment returns `price = 1` per item; the `tender.amount = 1` is a Phase 1 fixed value carried forward by the integration team. We do NOT compute a sum of prices; the test POS data is placeholder (Constitution XIII) and tendering is out of scope (Constitution XII).

### Response parsing

`_parse_check_response` now also computes `item_count` to return alongside `check_number` and `status`:

```python
def _parse_check_response(response: httpx.Response, items: list[tuple[int, int]]) -> dict[str, Any]:
    ...
    item_count = sum(qty for _, qty in items)   # what the agent will speak
    return {"check_number": check_number, "item_count": item_count, "status": status}
```

Computing `item_count` from the **request** (not the response) is intentional: the POS response body's `menuItems` is not guaranteed to round-trip in the same shape. The cart sent is the source of truth for what the user is told.

## Wire example: 3-item POST

```http
POST /checks HTTP/1.1
Host: integracore.acthosts.com
accept: */*
Content-Type: application/json
Simphony-OrgShortName: act
Simphony-LocRef: actdemo
Simphony-RvcRef: 60
Authorization: Bearer eyJhbGciOi...

{
  "header": {
    "locRef": "actdemo",
    "rvcRef": 60,
    "status": "open",
    "language": "en-US",
    "guestCount": 0,
    "orderTypeRef": 11,
    "orgShortName": "act",
    "idempotencyId": "8fe9c3c5db2d4f0eb1e1a2b6f0a1c2d3",
    "isTrainingCheck": false,
    "orderChannelRef": 1,
    "checkEmployeeRef": 112,
    "tableGroupNumber": 0
  },
  "menuItems": [
    {"quantity": 2, "menuItemId": 20000004},
    {"quantity": 1, "menuItemId": 20000001}
  ],
  "tenders": [
    {"tenderId": 1002, "amount": 1}
  ]
}
```

Response (200 OK, abbreviated):

```json
{
  "header": {
    "checkNumber": 12345,
    "status": "open",
    ...
  },
  ...
}
```

Agent surfaces: `{"check_number": 12345, "item_count": 3, "status": "open"}` (3 = sum of 2 + 1).

## Constitutional cross-references

- **Constitution VI** (Idempotency): preserved. Every POST — original + retry — gets a fresh UUID v4. Cart contents never affect the id.
- **Constitution VII** (Bearer Token Lifecycle): preserved. The 401 refresh path is unchanged code.
- **Constitution III** (Tool-Calling = Only Path): preserved. `create_check` is invoked only by `place_order`.
- **Constitution VIII** (Latency Budget): the multi-item POST is the same single round-trip as Phase 1's single-item POST — no new latency cost. The 5-second `/checks` timeout still bounds the worst case (FR-021).
