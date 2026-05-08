# LiveKit Cafex

Browser-based voice ordering demo for Social Coffee. A user starts a LiveKit voice session, builds a cart from the fixed drink menu, and the agent opens a real check in the Simphony POS before reading back the check number.

## Run

Follow the full setup and smoke-test runbook in [specs/001-voice-drink-order/quickstart.md](specs/001-voice-drink-order/quickstart.md).

Short version:

```powershell
python -m venv .venv
. .venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
```

Edit `.env` with real LiveKit, ElevenLabs, Google, and POS credentials. Never commit `.env`.

The quickstart covers:

- `python -m agent.pos_client --probe-auth`
- `python -m agent.server`
- `python -m agent.agent` (defaults to LiveKit `dev`; explicit form is `python -m agent.agent dev`)
- serving `web/` with `python -m http.server 8000`

## Phase 2 Manual Tests

Phase 2 is specified in [specs/002-multi-item-voice-order/spec.md](specs/002-multi-item-voice-order/spec.md), planned in [specs/002-multi-item-voice-order/plan.md](specs/002-multi-item-voice-order/plan.md), and fully scripted in [specs/002-multi-item-voice-order/quickstart.md](specs/002-multi-item-voice-order/quickstart.md).

Run the same local stack:

```powershell
python -m agent.agent dev
python -m http.server 8000 --directory web
```

Then execute the Phase 2 quickstart scripts:

- Test 1: composite multi-item utterance, e.g. "Two lattes and an espresso, that's it."
- Test 2: cart read-back through `get_cart`.
- Test 3: removal, including clear and decrement semantics.
- Test 4: checkout phrase triggers exactly one POS `/checks` POST.
- Test 5: barge-in while the agent is speaking.
- Test 6: quantity greater than 5 asks for confirmation before splitting.
- Test 7: 10-item cart cap.
- Test 8: checkout failure preserves the cart for retry.
- Test 9: inherited Phase 1 silence handling.
- Test 10: no-progress re-prompt after off-topic turns.

## Project References

- Constitution: [.specify/memory/constitution.md](.specify/memory/constitution.md)
- Phase 1 feature spec: [specs/001-voice-drink-order/spec.md](specs/001-voice-drink-order/spec.md)
- Phase 1 implementation plan: [specs/001-voice-drink-order/plan.md](specs/001-voice-drink-order/plan.md)
- Manual verification: [specs/001-voice-drink-order/manual-verification.md](specs/001-voice-drink-order/manual-verification.md)
- Phase 2 feature spec: [specs/002-multi-item-voice-order/spec.md](specs/002-multi-item-voice-order/spec.md)
- Phase 2 implementation plan: [specs/002-multi-item-voice-order/plan.md](specs/002-multi-item-voice-order/plan.md)
- Phase 2 quickstart: [specs/002-multi-item-voice-order/quickstart.md](specs/002-multi-item-voice-order/quickstart.md)
