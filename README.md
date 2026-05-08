# LiveKit Cafex

Browser-based voice ordering demo for Social Coffee. A user starts a LiveKit voice session, orders one drink from the fixed menu, and the agent opens a real check in the Simphony POS before reading back the check number.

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

## Project References

- Constitution: [.specify/memory/constitution.md](.specify/memory/constitution.md)
- Feature spec: [specs/001-voice-drink-order/spec.md](specs/001-voice-drink-order/spec.md)
- Implementation plan: [specs/001-voice-drink-order/plan.md](specs/001-voice-drink-order/plan.md)
- Manual verification: [specs/001-voice-drink-order/manual-verification.md](specs/001-voice-drink-order/manual-verification.md)
