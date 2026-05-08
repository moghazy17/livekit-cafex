# Phase 1 Data Model: Voice Drink Order

**Date**: 2026-05-08
**Plan**: [plan.md](./plan.md) | **Spec**: [spec.md](./spec.md)

This is the data model for in-process state and inter-component messages. Per Constitution XI, nothing here is persisted; this document describes shapes, not storage.

---

## MenuItem (in-process, hardcoded)

The 12-item drink menu lives in `agent/menu.py` as a list of `MenuItem` dicts.

| Field | Type | Constraints | Source |
|---|---|---|---|
| `name` | string | Canonical display name. Used in agent speech and on-screen confirmations. Unique across menu. | Hardcoded |
| `menu_item_id` | int | The `menuItemId` sent in the POS `/checks` body. Unique. | Hardcoded (from spec) |
| `aliases` | list[string] | Lowercase STT-tolerant variants. May include the canonical name in lowercase. | Hardcoded |

**Concrete entries** (the canonical 12, copy of spec Key Entities):

```python
MENU = [
    {"name": "Espresso",       "menu_item_id": 20000001, "aliases": ["espresso", "expresso"]},
    {"name": "Cappuccino",     "menu_item_id": 20000002, "aliases": ["cappuccino", "capuccino", "cappucino"]},
    {"name": "Cortado",        "menu_item_id": 20000003, "aliases": ["cortado"]},
    {"name": "Latte",          "menu_item_id": 20000004, "aliases": ["latte", "regular latte"]},
    {"name": "Macchiato",      "menu_item_id": 20000005, "aliases": ["macchiato", "machiato", "mocchiato"]},
    {"name": "Flat White",     "menu_item_id": 20000006, "aliases": ["flat white"]},
    {"name": "Americano",      "menu_item_id": 20000008, "aliases": ["americano", "americana"]},
    {"name": "Spanish Latte",  "menu_item_id": 20000014, "aliases": ["spanish latte"]},
    {"name": "Iced Americano", "menu_item_id": 20000015, "aliases": ["iced americano", "ice americano"]},
    {"name": "Iced Latte",     "menu_item_id": 20000016, "aliases": ["iced latte", "ice latte"]},
    {"name": "Hot Latte",      "menu_item_id": 20000017, "aliases": ["hot latte"]},
    {"name": "Hot Americano",  "menu_item_id": 20000018, "aliases": ["hot americano"]},
]
```

**Validation rules**:
- `menu_item_id` 20000013 MUST NOT appear (FR-014, the mislabeled duplicate "Flat White").
- `name` values are the strict whitelist for `place_order`'s input parameter (case-insensitive). Anything else returns the safety-net error per FR-022.
- Alias lookup is case-insensitive; canonical-name lookup is case-insensitive. Note that the alias lists shown above intentionally do NOT include "hot latte" under `Latte`'s aliases — the user-supplied alias list put it there but the canonical-qualifier rule (FR-013) treats "hot latte" as the distinct `Hot Latte` item.

**Helpers exposed by `menu.py`**:
- `get_menu_for_prompt() -> str`: returns a numbered list of canonical names suitable for the system-prompt `{menu_list}` slot.
- `find_item(name: str) -> MenuItem | None`: case-insensitive exact match against `name`. (No alias resolution here — the LLM is expected to call the tool with the canonical name per the system prompt. Aliases live in the prompt only as recognition hints.)

---

## VoiceSession (in-memory, agent process)

One `VoiceSession` corresponds to one room participant and lives in the agent's entrypoint coroutine. Not persisted; not shared across requests.

| Field | Type | Initial | Notes |
|---|---|---|---|
| `state` | enum | `idle` | One of: `idle`, `connecting`, `listening`, `thinking`, `speaking`, `done`. Drives the frontend status indicator via published room metadata or RPC. |
| `transcript` | list[Turn] | `[]` | Append-only. Each turn is `{role: "user"|"agent", text: string, ts: float}`. Lives in browser DOM mirror; agent process keeps its own copy only as long as the LLM context window needs it. |
| `confirmed_check_number` | int \| None | `None` | Set exactly once on a successful `place_order` return. Read by the frontend display logic. |
| `pos_failure_count` | int | `0` | Counts user-visible POS failures in this session. When it reaches 2, the agent speaks goodbye and ends the session per FR-024a. (Backend transparent 401 retries do NOT increment this counter.) |
| `silence_reprompted` | bool | `False` | Flips to True on the first silence/unintelligible re-prompt; second timeout ends the session per FR-008a. |

**State transitions** (high-level; framework controls the fine-grained transitions):

```text
idle
  └── (Start Order clicked → token issued → room joined)
connecting
  └── (room connected → greeting played out)
listening ⇄ thinking ⇄ speaking
  ├── (place_order success → speaking confirmation → done)
  ├── (place_order failure ×2 OR silence ×2 → speaking goodbye → done)
  └── (User clicks End Session → done)
done
```

---

## CheckRequest (POS-bound)

Built fresh inside `pos_client.create_check()` per call; never reused.

| Field | Type | Source | Notes |
|---|---|---|---|
| `idempotency_id` | string (UUID v4 hex) | `uuid.uuid4().hex` per call | Constitution VI; new even on FR-029 retry per R-5. |
| `menu_item_id` | int | Caller (the tool) | Validated upstream against `menu.py`. |

The full `/checks` body shape this maps to is documented in `contracts/pos.simphony.md`. All of: `header.locRef`, `header.rvcRef`, `header.orgShortName`, `header.orderTypeRef`, `header.checkEmployeeRef`, `header.orderChannelRef`, `tenders[0].tenderId`, `tenders[0].amount` are static values pulled from env, not part of the per-request data model.

---

## CheckResponse (POS-returned)

Parsed in `pos_client.create_check()`; only the fields the agent actually uses are surfaced.

| Field | Type | Source | Notes |
|---|---|---|---|
| `check_number` | int | `response.header.checkNumber` | The single value spoken back to the user. |
| `status` | string | `response.header.status` | Should always be `"open"` for our flow. Asserted; mismatch is a hard error. |

The full POS response is much larger; the rest is ignored (no price reading per FR-025 / Constitution XIII).

---

## PosToken (in-memory, module-level in `pos_client.py`)

Holds the bearer token and refresh state. Single shared instance per process (Constitution VII).

| Field | Type | Source | Notes |
|---|---|---|---|
| `access_token` | string | `/oauth2/token` response | Sent as `Authorization: Bearer <access_token>` on every `/checks` call. |
| `acquired_at` | float (epoch seconds) | `time.time()` at fetch | For logging/diagnostics. |
| `expires_at_unix` | int (epoch seconds) | `expires_in` field of token response | Per Constitution VII Operational Constraints, this is treated as a Unix timestamp, not a duration. May be informational only since refresh is lazy on 401 (FR-029). |

---

## Tool I/O — `place_order`

The shape the LLM sees for the `place_order` function. (Detailed schema in `contracts/place_order.tool.md`.)

**Input**:

| Field | Type | Constraints |
|---|---|---|
| `menu_item_name` | string | Must equal one of the 12 canonical names (case-insensitive). |

**Output (success)**:

```json
{ "check_number": 12345, "item_name": "Latte", "status": "open" }
```

**Output (failure)**:

```json
{ "error": "<human-readable reason>" }
```

Exhaustive failure reasons:
- `"Item not on menu"` — safety net per FR-022.
- `"POS request failed"` — non-2xx, network error, or timeout per FR-021. Single message; details only in logs.

---

## Token-mint endpoint (`POST /token`)

The FastAPI endpoint that gives the browser a LiveKit room token.

**Request**:

| Field | Type | Notes |
|---|---|---|
| `room` | string \| null | Optional client-provided room name. Defaults to a server-generated UUID. |
| `identity` | string \| null | Optional client-provided participant identity. Defaults to a server-generated UUID. |

**Response**:

| Field | Type | Notes |
|---|---|---|
| `token` | string | Signed LiveKit access token. Short TTL (e.g., 10 minutes). |
| `url` | string | The `LIVEKIT_URL` from env so the frontend doesn't need its own copy. |
| `room` | string | Echo of resolved room name. |
| `identity` | string | Echo of resolved participant identity. |

The token's grants: `roomJoin: true`, `room: <resolved>`, `canPublish: true`, `canSubscribe: true`.

---

## Constraints (cross-cutting)

- All Python field types use the standard library. No Pydantic models are required for in-process state, though the FastAPI endpoint MAY use Pydantic for request/response validation (it is already a transitive dep of FastAPI).
- All ids that touch the POS (`idempotency_id`) are UUID v4 hex per Constitution VI.
- No data here is logged with PII. Transcripts are not written to disk (Constitution XI).
