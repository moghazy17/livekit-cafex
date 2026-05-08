"""FastAPI token server for browser LiveKit room access."""

from __future__ import annotations

import datetime as dt
import os
import uuid

import uvicorn
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from livekit import api
from pydantic import BaseModel


def _required_livekit_env() -> tuple[str, str, str]:
    load_dotenv()
    url = os.getenv("LIVEKIT_URL")
    key = os.getenv("LIVEKIT_API_KEY")
    secret = os.getenv("LIVEKIT_API_SECRET")
    if not url or not key or not secret:
        raise RuntimeError("LiveKit credentials not configured")
    return url, key, secret


class TokenRequest(BaseModel):
    room: str | None = None
    identity: str | None = None


class TokenResponse(BaseModel):
    token: str
    url: str
    room: str
    identity: str


app = FastAPI(title="LiveKit Cafex Token Server")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.on_event("startup")
async def validate_livekit_config() -> None:
    _required_livekit_env()


@app.post("/token", response_model=TokenResponse)
async def create_token(request: TokenRequest | None = None) -> TokenResponse:
    try:
        livekit_url, api_key, api_secret = _required_livekit_env()
    except RuntimeError as exc:
        raise HTTPException(status_code=500, detail="LiveKit credentials not configured") from exc

    request = request or TokenRequest()
    room = request.room or f"voice-order-{uuid.uuid4().hex[:12]}"
    identity = request.identity or f"user-{uuid.uuid4().hex[:12]}"
    token = (
        api.AccessToken(api_key, api_secret)
        .with_identity(identity)
        .with_name(identity)
        .with_ttl(dt.timedelta(minutes=10))
        .with_grants(
            api.VideoGrants(
                room_join=True,
                room=room,
                can_publish=True,
                can_subscribe=True,
            )
        )
        .to_jwt()
    )

    return TokenResponse(token=token, url=livekit_url, room=room, identity=identity)


def main() -> None:
    load_dotenv()
    host = os.getenv("TOKEN_SERVER_HOST", "0.0.0.0")
    port = int(os.getenv("TOKEN_SERVER_PORT", "7880"))
    uvicorn.run("agent.server:app", host=host, port=port, reload=False)


if __name__ == "__main__":
    main()
