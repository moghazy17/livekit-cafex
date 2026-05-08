# Contract: `POST /token` (FastAPI Token-Mint Endpoint)

**Type**: HTTP endpoint
**Owner**: `agent/server.py`
**Purpose**: Mint a short-lived LiveKit room access token so the static frontend can join a room without holding the LiveKit API secret.

---

## Endpoint

```
POST /token
Content-Type: application/json
```

## Request body

```json
{
  "room": "string (optional)",
  "identity": "string (optional)"
}
```

| Field | Type | Required | Notes |
|---|---|---|---|
| `room` | string | no | If omitted, the server generates a UUID-based room name. The agent worker dispatcher matches on room name to attach the agent to the room. |
| `identity` | string | no | Participant identity in the room. If omitted, the server generates one. Two clients with the same identity will collide; for the demo we always default to a fresh UUID. |

Empty body (`{}`) is also valid — both fields are optional.

## Response (200)

```json
{
  "token": "eyJhbGciOiJIUzI1NiIs...",
  "url": "wss://<project>.livekit.cloud",
  "room": "voice-order-3f2c...",
  "identity": "user-9a1b..."
}
```

| Field | Type | Notes |
|---|---|---|
| `token` | string | Signed JWT. TTL 10 minutes. Grants: `roomJoin: true`, `room: <resolved>`, `canPublish: true`, `canSubscribe: true`. |
| `url` | string | The LiveKit URL from `LIVEKIT_URL` env var, so the frontend has a single source of config. |
| `room` | string | Resolved room name (echo of input, or generated). |
| `identity` | string | Resolved identity (echo of input, or generated). |

## Errors

| Status | Body | Cause |
|---|---|---|
| 500 | `{"detail": "LiveKit credentials not configured"}` | One of `LIVEKIT_URL`, `LIVEKIT_API_KEY`, `LIVEKIT_API_SECRET` is missing. The service should not actually start in this state (Constitution V); a 500 here means startup misconfiguration that slipped through. |

No 4xx surface — the endpoint is permissive on body shape. There is no end-user authentication on this endpoint by design (Spec assumption: "No end-user authentication"). For a real deployment the endpoint would need an upstream auth gate; out of scope here.

## CORS

Permissive in dev (`allow_origins=["*"]`) so a `file://` or `http://localhost:8000`-served frontend can hit it. Production tightening is out of scope.

## Implementation notes

- Token build uses the `livekit-api` Python package (`AccessToken` + `VideoGrants`). No hand-rolled JWT.
- The endpoint is co-located with the agent worker only for convenience; both share the same `.env` and the same process. They are distinct concerns and each could be split into its own process later without spec impact.
