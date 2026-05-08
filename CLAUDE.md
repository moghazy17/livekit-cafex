<!-- SPECKIT START -->
Active feature plan: `specs/002-multi-item-voice-order/plan.md`

Phase 2 (multi-item carts, quantities, improved frontend, barge-in,
session safety rails) builds on Phase 1 (`specs/001-voice-drink-order/`).
Read the Phase 2 `plan.md` (and the linked `spec.md`, `research.md`,
`data-model.md`, `quickstart.md`, and `contracts/`) for the Phase 2 delta —
new cart-based tool surface, multi-item POS payload shape, data-channel
contract, system prompt rewrite, and manual test plan. Phase 1 contracts
remain authoritative for anything Phase 2 doesn't override (POS auth,
env vars, menu identity, idempotency, modifier-stripping rules, FR-008a
silence handling). The constitution at `.specify/memory/constitution.md`
governs principles; deviations are documented in each phase's `plan.md`.
<!-- SPECKIT END -->
