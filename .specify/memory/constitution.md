<!--
SYNC IMPACT REPORT
==================
Version change: 1.0.0 → 1.1.0
Bump rationale: MINOR — clarifies and expands two operational items without
removing or redefining any non-negotiable. Specifically:
  1. Principle VII (Bearer Token Lifecycle) now codifies lazy 401 refresh
     with a single retry, replacing the prior "skip refresh; let it fail"
     posture. Spec FR-029 and the user-approved deviation D-1 require this.
  2. Operational Constraints' configuration example renamed from
     SIMPHONY_* to POS_* to match the actual auth payload shape
     (userName/password, not OAuth2 client_credentials). Approved as
     deviation D-5.

Modified principles:
  - VII. Bearer Token Lifecycle — refresh policy made explicit.

Modified sections:
  - Operational Constraints — env-var example names updated; token-refresh
    bullet rewritten to describe lazy single-retry instead of expiry-driven
    proactive refresh.

Added sections: None.
Removed sections: None.

Templates requiring updates: None for this bump.
Follow-up TODOs: None.
-->

# LiveKit Cafex Voice Agent Constitution

A browser-based voice agent demo for a café. The agent takes spoken drink
orders and creates real open checks in the Simphony POS via its REST API.
This is a single-purpose demo, not a production system. The principles below
are non-negotiable for the lifetime of the demo and override any conflicting
convenience, abstraction, or "best practice" reflex.

## Core Principles

### I. Single Responsibility (NON-NEGOTIABLE)

The agent only takes drink orders from the fixed menu defined in code. It
MUST NOT answer general questions, engage in small talk beyond minimal
greetings and order confirmations, or handle anything off-menu. Any feature
request that broadens scope is rejected by default.

**Rationale:** Scope creep is the single largest risk to a voice demo. A
narrow surface lets us tune prompts, latency, and tool behavior to one
job and do that one job well.

### II. Fixed Stack (NON-NEGOTIABLE)

The runtime stack is fixed:
- **Orchestration:** LiveKit Agents (Python)
- **STT:** ElevenLabs Scribe
- **LLM:** Gemini 2.5 Flash-Lite
- **TTS:** ElevenLabs Flash v2.5

Providers MUST NOT be swapped without explicit approval recorded as a
constitutional amendment. "Trying out" an alternative is not a license to
swap.

**Rationale:** Latency, voice character, and tool-calling fidelity are
properties of the specific provider mix. Swapping any one component
invalidates prior tuning.

### III. Tool-Calling is the Only Path to an Order (NON-NEGOTIABLE)

The LLM MUST NOT confirm an order in text without first:
1. Calling the `place_order` tool,
2. Receiving a real check number from the POS,
3. Reading that exact check number back to the user.

If the POS call fails, the agent MUST say so honestly. Fabricating a check
number — even a plausible-looking one — is a hard failure.

**Rationale:** The whole point of the demo is that the spoken confirmation
corresponds to a real row in Simphony. A hallucinated confirmation breaks
the demo's only claim.

### IV. Single Source of Truth for the Menu

The drink menu is hardcoded in one Python module: `menu.py`. Both the
system-prompt rendering and the `place_order` tool MUST read from this
single module. No duplicated lists, no fetch-at-runtime, no "config" copy.

**Rationale:** Two menus drift. One menu cannot.

### V. Secrets and Identifiers Live in the Environment

POS credentials, base URL, and Simphony `org` / `loc` / `rvc` identifiers
MUST come from environment variables only. They MUST NOT be committed to
the repository or hardcoded in source. A `.env.example` documenting the
expected variable names is permitted; a `.env` with real values is not.

**Rationale:** This is a demo against a shared/test POS. A leaked
credential would affect more than this project.

### VI. Idempotency on Every Check Creation (NON-NEGOTIABLE)

Every `POST /checks` call MUST include a unique `idempotencyId` generated
fresh per call as a UUID v4. Reusing an `idempotencyId` is a known failure
mode per the API documentation and MUST NOT happen even on retries.

**Rationale:** A reused id silently changes server behavior. Generating
fresh per call is the only safe default.

### VII. Bearer Token Lifecycle

The bearer token is obtained once at startup via `POST /oauth2/token` and
reused for subsequent calls. When a `/checks` call returns HTTP 401 (the
token has expired or been rejected), the client MUST perform exactly one
re-authentication via `POST /oauth2/token` and exactly one retry of the
original `/checks` call with the new token, using a freshly generated
`idempotencyId` for the retry. No third retry. No retry loop. If the
retry also fails, the order-tool returns the structured error to the
caller. This refresh path is transparent to the user — only logs reveal
it. The token response's `expires_in` field appears to be a Unix
timestamp rather than a duration in seconds; client logic that inspects
it MUST interpret it as such, though the lazy 401-driven refresh above
makes proactive expiry inspection unnecessary for the demo.

**Rationale:** A lazy 401 refresh is the simplest path that recovers from
stale tokens without burning the user-visible retry quota or guessing at
expiry semantics. Capping the retry at exactly one prevents loops on
genuinely down POS endpoints. Misinterpreting `expires_in` as a duration
would cause either premature refresh storms or stale-token 401s
mid-order if proactive refresh were used; the lazy form sidesteps that.

### VIII. Latency Budget

End-to-end response time — from the moment the user stops talking until
TTS audio begins — MUST target under **1.5 seconds** under normal
conditions. The POS round-trip is a known fixed cost added on the
confirmation turn and is exempted from this budget for that turn only.

**Rationale:** Voice UX collapses past ~1.5s of silence. Anything that
adds latency to non-confirmation turns must be justified against this
budget.

### IX. Minimal Surface Area

The codebase has **at most three top-level modules**:
1. Agent logic (LiveKit session, prompt, turn loop)
2. POS client + tools (HTTP client, OAuth, `place_order` tool)
3. Frontend (browser client)

No premature abstractions, no plugin systems, no DI containers, no
"interfaces for future swappability." If a fourth module is proposed, it
requires a constitutional amendment.

**Rationale:** Three modules is enough to demo and small enough to read in
one sitting. Every additional layer is latency, ambiguity, or both.

### X. Graceful Off-Menu Refusal

When the user requests something off-menu, the agent MUST refuse by name
("we don't have iced matcha today") and offer the closest on-menu
alternative. Silent refusal, generic "I can't help with that," or
pretending an off-menu item exists are all forbidden.

**Rationale:** Specific refusal preserves the conversational flow and
keeps the user inside the success funnel.

### XI. No Persistence Beyond the Process

The agent MUST NOT persist orders, transcripts, or session state to disk
or to any external store. The Simphony POS is the source of truth for
orders. Process restart is a clean slate.

**Rationale:** Persistence introduces a second source of truth and
demands consistency machinery this demo does not need.

### XII. Honesty About Scope (NON-NEGOTIABLE)

The `/checks` endpoint creates an **open** check. It does not settle
payment. The agent MUST NOT claim payment was processed. The exact
confirmation wording is:

> "Your order is in. Your check number is N."

Wording such as "Payment received," "Charged," or "Paid" is forbidden.

**Rationale:** Misrepresenting payment status is a real-world harm vector
even in a demo. The wording above is precise and accurate.

### XIII. Honesty About Prices

The test POS environment returns `price = 1` for every item. The agent
SHOULD read the `price` field from the POS response if present, but MUST
NOT pretend the test prices reflect real money. For this demo it is
acceptable — and preferred — to omit price from the spoken confirmation
entirely.

**Rationale:** Reading "$1.00" aloud for a latte misrepresents the demo.
Silence on price is more honest than a wrong number.

## Operational Constraints

The following are operational corollaries of the principles above and
carry the same weight:

- **Configuration:** All POS connection parameters (`POS_BASE_URL`,
  `POS_USERNAME`, `POS_PASSWORD`, `POS_BRANCH_NAME`, `POS_ORG_SHORT_NAME`,
  `POS_LOC_REF`, `POS_RVC_REF`) come from environment variables. The
  agent MUST fail loudly at startup if any required variable is missing.
  Naming uses the `POS_*` prefix because the actual auth payload is
  `userName` / `password` (not OAuth2 client_credentials), so
  `SIMPHONY_OAUTH_*` would mislead.
- **Idempotency key generation:** UUID v4 via the standard library
  (`uuid.uuid4()`); no custom generation, no time-based ids. A FRESH
  UUID is generated for every `POST /checks`, including the retry call
  in the lazy 401 refresh path. Idempotency ids are NEVER reused.
- **Token refresh:** Lazy refresh on 401 from `/checks` — exactly one
  re-authentication, exactly one retry, no loop. Refresh latency is
  exempted from the 1.5s non-confirmation latency budget but is bounded
  by the 5-second `/checks` budget (FR-021).
- **Latency target:** 1.5s p50 from end-of-utterance to TTS-start under
  normal network conditions. Confirmation turns include the POS RTT and
  are measured separately.
- **Error surface:** POS failures during `place_order` MUST surface to the
  user as a spoken acknowledgment of failure ("I couldn't place that
  order — please try again"), not as silence and not as a fake success.

## Development Workflow & Scope Discipline

- **Module count is a hard ceiling.** Three top-level modules. Adding a
  fourth requires an amendment to Principle IX.
- **No tests are required for this demo,** but any test added MUST NOT
  mock the POS in a way that hides the real failure modes (idempotency
  collisions, expires_in semantics, 401 on stale token). Mocking is
  permitted only for fast feedback on prompt/tool wiring.
- **Reviews focus on three questions:**
  1. Does this change broaden scope beyond Principle I?
  2. Does this change introduce a fourth module or a hidden abstraction
     (Principle IX)?
  3. Does this change introduce a path where the agent confirms an order
     without a real check number (Principle III)?
  Any "yes" requires either a redesign or a constitutional amendment.
- **Commits referencing scope expansion** ("add support for food",
  "answer FAQs") are rejected by default.

## Governance

This constitution supersedes all other practices, conventions, and
preferences in this repository.

- **Amendments** are made by editing this file. Each amendment MUST
  update `CONSTITUTION_VERSION` per semantic versioning:
  - **MAJOR**: Removing a principle, redefining a NON-NEGOTIABLE, or
    reversing a governance rule.
  - **MINOR**: Adding a principle or materially expanding guidance.
  - **PATCH**: Wording, typo fixes, clarifications that do not change
    intent.
- **Compliance review:** Every PR description MUST note any principle it
  touches. PRs that change `place_order`, the menu module, the OAuth
  flow, or the agent's confirmation wording explicitly call out which
  principles (III, IV, VII, XII) are in scope for review.
- **Runtime guidance:** Project-specific runtime conventions (file
  layout, environment variable names, local dev commands) live in
  `README.md` and any plan/spec artifacts under `specs/`. Those
  documents reference this constitution; this constitution does not
  reference them.
- **Conflict resolution:** When a runtime guidance document contradicts
  this constitution, this constitution wins and the runtime document
  MUST be corrected.

**Version**: 1.1.0 | **Ratified**: 2026-05-08 | **Last Amended**: 2026-05-08
