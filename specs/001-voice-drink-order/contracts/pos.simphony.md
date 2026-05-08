# Contract: Simphony POS (External, Fixed)

**Type**: External REST API. NOT designed by this project — restated here for our reference.
**Owner**: External (Integracore / Oracle Simphony). Source: spec input.
**Constitutional anchor**: Operational Constraints (env-driven config).

This document does NOT make design decisions. It pins down exactly what we send and what we read from the existing API so implementation can be done without re-reading the spec input.

---

## Auth — `POST /oauth2/token`

**Request**:

```http
POST {POS_BASE_URL}/oauth2/token
accept: */*
Content-Type: application/json

{
  "userName": "<POS_USERNAME>",
  "password": "<POS_PASSWORD>",
  "branchName": "<POS_BRANCH_NAME>"
}
```

**Response (2xx)**:

```json
{
  "access_token": "...",
  "token_type": "Bearer",
  "expires_in": 1717459200
}
```

- `expires_in` is a **Unix timestamp** (epoch seconds at which the token expires), not a duration.
  Constitution VII; spec Assumption.
- `access_token` is what we attach to subsequent calls.

**Failure modes the agent treats**:
- Non-2xx at startup → service refuses to start (FR-027). No retry on startup auth.
- 401 mid-session on a `/checks` call → triggers FR-029's lazy refresh (one-shot retry, new idempotency id).

---

## Create Check — `POST /checks`

**Request**:

```http
POST {POS_BASE_URL}/checks
accept: */*
Content-Type: application/json
Simphony-OrgShortName: act
Simphony-LocRef: actdemo
Simphony-RvcRef: 60
Authorization: Bearer <access_token>

{
  "header": {
    "locRef": "actdemo",
    "rvcRef": 60,
    "status": "open",
    "language": "en-US",
    "guestCount": 0,
    "orderTypeRef": 11,
    "orgShortName": "act",
    "idempotencyId": "<UUID v4 hex, fresh per call>",
    "isTrainingCheck": false,
    "orderChannelRef": 1,
    "checkEmployeeRef": 112,
    "tableGroupNumber": 0
  },
  "menuItems": [
    { "quantity": 1, "menuItemId": <int from agent/menu.py> }
  ],
  "tenders": [
    { "tenderId": 1002, "amount": 1 }
  ]
}
```

**Header values come from env**: `POS_ORG_SHORT_NAME`, `POS_LOC_REF`, `POS_RVC_REF`. The body's `locRef`, `rvcRef`, `orgShortName`, `orderTypeRef`, `orderChannelRef`, `checkEmployeeRef`, `tenderId` mirror env values (see plan.md "Configuration"). Static values are kept consistent across header and body.

**`idempotencyId`**: generated inside `pos_client.create_check()` per call as `uuid.uuid4().hex`. Never reused, even on the FR-029 retry (per R-5).

**`menuItemId`**: looked up from `agent/menu.py` for the resolved canonical name. The agent NEVER sends `20000013` (FR-014).

**Quantity**: always `1` (single-drink phase).

**Tender**: included with `amount: 1` per the fixed external contract, but the check stays `status: "open"` — this is NOT a settlement; it is the shape Simphony requires for an open check in this revenue center. No payment claim is made anywhere in the agent's spoken output (Constitution XII).

---

## Response (2xx) — fields the agent reads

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

| Field | Used? | Notes |
|---|---|---|
| `header.checkNumber` | YES | The single value spoken back to the user (FR-023) and displayed on screen (FR-005). |
| `header.status` | YES (asserted) | Expected to be `"open"`. If it isn't, treat as failure. |
| (everything else) | NO | Ignored. Crucially, prices in the response are NOT spoken (Constitution XIII, FR-025). |

---

## Failure modes treated by the agent

| HTTP status / event | Agent behavior |
|---|---|
| 2xx, body parses, has `header.checkNumber` (int) | success → confirmation flow |
| 2xx, body missing `header.checkNumber` or non-int | treat as failure → "POS request failed" |
| 401 | FR-029: refresh token, retry once with new id, both inside 5s budget |
| Any other non-2xx | failure → "POS request failed" |
| Timeout (>5s including any retry) | failure → "POS request failed" |
| Transport error (DNS, connection refused, TLS error) | failure → "POS request failed" |

The agent never invents a `checkNumber` under any failure mode (Constitution III, FR-021).

---

## Notes for the implementer

- This contract is stable for the demo. Do not introduce client-side modeling that diverges from these field names.
- The agent reads only `header.checkNumber` (and asserts `header.status == "open"`). Resist the temptation to propagate the rest of the response into agent state.
- The 5-second budget in FR-021 covers the **entire** request lifecycle including any FR-029 401 refresh + retry. Use a single `httpx.AsyncClient` with `timeout=httpx.Timeout(5.0)` configured at the call boundary.
