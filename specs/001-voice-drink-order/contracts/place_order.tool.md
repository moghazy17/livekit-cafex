# Contract: `place_order` LLM Tool

**Type**: LLM function-call tool
**Owner**: `agent/agent.py` (registration); `agent/pos_client.py` (network call); `agent/menu.py` (validation)
**Constitutional anchors**: III (tool-calling = only path), VI (idempotency), XII (honesty about scope)

---

## Purpose (description shown to the LLM)

> Place an order for ONE drink from the menu. Only call this after the user has clearly named one specific drink that exists in the menu. Do NOT call this for off-menu items or ambiguous utterances.

## JSON Schema (input)

```json
{
  "type": "object",
  "properties": {
    "menu_item_name": {
      "type": "string",
      "description": "The canonical name of one drink, exactly as listed in the system-prompt menu (e.g. 'Latte', 'Iced Americano', 'Hot Latte'). Case-insensitive."
    }
  },
  "required": ["menu_item_name"],
  "additionalProperties": false
}
```

## Output shape

### Success

```json
{
  "check_number": 12345,
  "item_name": "Latte",
  "status": "open"
}
```

- `check_number` (int): the value parsed from `header.checkNumber` of the POS `/checks` 2xx response.
- `item_name` (string): the canonical name corresponding to the resolved `menu_item_id`. Echoed back so the LLM can plug it into FR-023's confirmation line without re-deriving it.
- `status` (string): always `"open"` for the demo's flow.

### Failure

```json
{ "error": "<human-readable reason>" }
```

Allowed values for `error`:
- `"Item not on menu"` — input did not match any of the 12 canonical names. Safety net per FR-022; should be unreachable if the system prompt is followed.
- `"POS request failed"` — non-2xx response, transport error, or timeout > 5s. Spec FR-021. Single phrase; finer-grained details live in the agent process logs only.

## Pre-conditions

1. POS bearer token present (acquired at startup per FR-026 / FR-027).
2. The agent has resolved one canonical menu item from the user's utterance — applying silent normalization (FR-016a) for any out-of-scope modifiers and the qualifier-vs-modifier decision rule for `hot`/`iced`/`spanish`.

## Post-conditions

- On success: exactly one open check exists in the POS for the chosen item with `quantity: 1`. Spoken/displayed `check_number` is the value returned.
- On failure: no fabricated `check_number` is returned, spoken, or displayed (Constitution III, FR-021, FR-024, FR-029).

## Behavior (server-side)

1. Resolve `menu_item_name` (case-insensitive) against `menu.find_item(...)`. If `None`, return `{"error": "Item not on menu"}`. Do not contact the POS.
2. Build the `/checks` body using static config from env (org, loc, rvc, employee, order type, order channel, tender) plus the resolved `menu_item_id` and a freshly generated `uuid.uuid4().hex` for `idempotencyId`.
3. POST to `${POS_BASE_URL}/checks` with `Authorization: Bearer <token>` and the Simphony headers. 5-second total timeout per FR-021.
4. On HTTP 401: fetch a fresh bearer token using env credentials; build a NEW `idempotencyId` (per R-5); retry POST exactly once with the new token. The full sequence (first call + refresh + second call) MUST complete inside the same 5s budget; if not, fail.
5. On 2xx: parse `header.checkNumber`, return success shape.
6. On any non-2xx (after the FR-029 retry, if applicable), transport error, or timeout: return `{"error": "POS request failed"}`. Log the underlying status code / exception loudly server-side.

## Caller obligations (system prompt)

- Call exactly once per confirmed order in a session. Repeated calls within a single session are a bug — the system prompt only allows a second call when the *first* one returned an `error` and the user has spoken a new drink (FR-024a).
- Pass only canonical names. The model is told "use canonical names from the menu list" in the system prompt; aliases like "expresso" stay on the user side and the LLM resolves them in its head before calling the tool.

## Test cases (from quickstart.md)

| # | Utterance | Expected tool call | Expected outcome |
|---|---|---|---|
| 1 | "I'll have a cappuccino" | `{ "menu_item_name": "Cappuccino" }` | success → spoken check number |
| 2 | "Can I get an iced latte" | `{ "menu_item_name": "Iced Latte" }` | success |
| 3 | "I want a hot latte" | `{ "menu_item_name": "Hot Latte" }` | success (NOT plain Latte) |
| 4 | "Just a latte" | `{ "menu_item_name": "Latte" }` | success (NOT Hot Latte) |
| 5 | "Do you have matcha?" | (no tool call) | spoken refusal + suggestion |
| 6 | "Coffee please" | (no tool call) | spoken clarifying question |
| 7 | (with `POS_BASE_URL` set to a bad URL) | tool call attempted | tool returns `{"error": "POS request failed"}`, agent speaks failure line |
| 8 | "I want a large oat-milk latte with no sugar" | `{ "menu_item_name": "Latte" }` (silent normalization, no acknowledgement) | normal success confirmation |
| 9 | "Decaf espresso" | `{ "menu_item_name": "Espresso" }` | normal success |
| 10 | "Extra hot cappuccino" | `{ "menu_item_name": "Cappuccino" }` ("extra hot" is a modifier here; `Cappuccino` has no qualified form) | normal success |
| 11 | (POS returns 401 once, then 200 on retry) | one tool call attempted; backend transparently re-auths and retries | success — user hears no error |
| 12 | (POS returns 401, refresh succeeds, retry returns 500) | one tool call attempted; tool returns `{"error": "POS request failed"}` | agent speaks failure line, FR-024a path begins |
