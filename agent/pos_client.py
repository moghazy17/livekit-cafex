"""Async client for Simphony POS auth and check creation."""

from __future__ import annotations

import argparse
import asyncio
import logging
import os
import time
import uuid
from dataclasses import dataclass
from typing import Any

import httpx
from dotenv import load_dotenv


logger = logging.getLogger(__name__)


class PosConfigError(RuntimeError):
    """Raised when required POS configuration is missing."""


class PosAuthError(RuntimeError):
    """Raised when POS authentication fails."""


class PosRequestError(RuntimeError):
    """Raised when POS check creation fails."""


@dataclass(slots=True)
class PosToken:
    access_token: str
    acquired_at: float
    expires_at_unix: int


_token: PosToken | None = None


def _required_env(name: str) -> str:
    value = os.getenv(name)
    if value is None or value == "":
        raise PosConfigError(f"missing required environment variable: {name}")
    return value


def _env_int(name: str) -> int:
    raw = _required_env(name)
    try:
        return int(raw)
    except ValueError as exc:
        raise PosConfigError(f"{name} must be an integer") from exc


def _base_url() -> str:
    return _required_env("POS_BASE_URL").rstrip("/")


def _mask_token(value: str | None) -> str:
    if not value:
        return "<none>"
    if len(value) <= 8:
        return "***"
    return f"{value[:4]}...{value[-4:]}"


async def authenticate(timeout: float = 5.0) -> None:
    """Authenticate against POS and store the bearer token in module state."""

    load_dotenv()
    url = f"{_base_url()}/oauth2/token"
    payload = {
        "userName": _required_env("POS_USERNAME"),
        "password": _required_env("POS_PASSWORD"),
        "branchName": _required_env("POS_BRANCH_NAME"),
    }

    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(timeout)) as client:
            response = await client.post(url, json=payload, headers={"accept": "*/*"})
    except httpx.HTTPError as exc:
        raise PosAuthError(f"POS authentication transport failure: {exc}") from exc

    if response.status_code < 200 or response.status_code >= 300:
        raise PosAuthError(f"POS authentication failed with HTTP {response.status_code}")

    try:
        body = response.json()
        access_token = body["access_token"]
        expires_at_unix = int(body["expires_in"])
    except (KeyError, TypeError, ValueError) as exc:
        raise PosAuthError("POS authentication response missing token fields") from exc

    global _token
    _token = PosToken(
        access_token=access_token,
        acquired_at=time.time(),
        expires_at_unix=expires_at_unix,
    )
    logger.info("pos auth OK expires_at_unix=%s", expires_at_unix)


def get_token() -> PosToken | None:
    """Return the current in-memory POS token for diagnostics."""

    return _token


def _headers(token: PosToken) -> dict[str, str]:
    return {
        "accept": "*/*",
        "Content-Type": "application/json",
        "Simphony-OrgShortName": _required_env("POS_ORG_SHORT_NAME"),
        "Simphony-LocRef": _required_env("POS_LOC_REF"),
        "Simphony-RvcRef": _required_env("POS_RVC_REF"),
        "Authorization": f"Bearer {token.access_token}",
    }


def _check_body(items: list[tuple[int, int]], idempotency_id: str) -> dict[str, Any]:
    if not items:
        raise ValueError("items must not be empty")

    loc_ref = _required_env("POS_LOC_REF")
    rvc_ref = _env_int("POS_RVC_REF")
    org_short_name = _required_env("POS_ORG_SHORT_NAME")

    return {
        "header": {
            "locRef": loc_ref,
            "rvcRef": rvc_ref,
            "status": "open",
            "language": "en-US",
            "guestCount": 0,
            "orderTypeRef": _env_int("POS_ORDER_TYPE_REF"),
            "orgShortName": org_short_name,
            "idempotencyId": idempotency_id,
            "isTrainingCheck": False,
            "orderChannelRef": _env_int("POS_ORDER_CHANNEL_REF"),
            "checkEmployeeRef": _env_int("POS_CHECK_EMPLOYEE_REF"),
            "tableGroupNumber": 0,
        },
        "menuItems": [{"quantity": qty, "menuItemId": menu_item_id} for menu_item_id, qty in items],
        "tenders": [{"tenderId": _env_int("POS_TENDER_ID"), "amount": 1}],
    }


def _parse_check_response(response: httpx.Response, items: list[tuple[int, int]]) -> dict[str, Any]:
    try:
        header = response.json()["header"]
        check_number = header["checkNumber"]
        status = header["status"]
    except (KeyError, TypeError, ValueError) as exc:
        raise PosRequestError("POS response missing check fields") from exc

    if not isinstance(check_number, int):
        raise PosRequestError("POS response checkNumber is not an integer")
    if status != "open":
        raise PosRequestError(f"POS response status is not open: {status!r}")

    return {"check_number": check_number, "item_count": sum(qty for _, qty in items), "status": status}


def _remaining_seconds(deadline: float) -> float:
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise PosRequestError("POS request timed out")
    return remaining


async def _post_check(
    client: httpx.AsyncClient,
    items: list[tuple[int, int]],
    token: PosToken,
) -> httpx.Response:
    idempotency_id = uuid.uuid4().hex
    started = time.monotonic()
    status: int | str = "cancelled"
    try:
        response = await client.post(
            f"{_base_url()}/checks",
            headers=_headers(token),
            json=_check_body(items, idempotency_id),
        )
        status = response.status_code
        return response
    except httpx.HTTPError:
        status = "transport_error"
        raise
    except asyncio.CancelledError:
        status = "timeout_or_cancelled"
        raise
    finally:
        latency_ms = (time.monotonic() - started) * 1000
        logger.info(
            "pos /checks status=%s latency_ms=%.1f idempotency_id=%s item_count=%s token=%s",
            status,
            latency_ms,
            idempotency_id,
            sum(qty for _, qty in items),
            _mask_token(token.access_token),
        )


async def create_check(items: list[tuple[int, int]]) -> dict[str, Any]:
    """Create one open POS check for one or more menu items."""

    load_dotenv()
    if not items:
        raise PosRequestError("POS check requires at least one item")
    if _token is None:
        raise PosRequestError("POS token missing; authenticate() must run before create_check()")

    deadline = time.monotonic() + 5.0
    try:
        async with asyncio.timeout(5.0):
            async with httpx.AsyncClient(timeout=httpx.Timeout(_remaining_seconds(deadline))) as client:
                response = await _post_check(client, items, _token)

                if response.status_code == 401:
                    logger.warning("pos /checks returned 401; refreshing token once")
                    try:
                        await authenticate(timeout=_remaining_seconds(deadline))
                    except PosAuthError as exc:
                        raise PosRequestError("POS token refresh failed") from exc
                    if _token is None:
                        raise PosRequestError("POS token missing after refresh")
                    client.timeout = httpx.Timeout(_remaining_seconds(deadline))
                    response = await _post_check(client, items, _token)

                if response.status_code < 200 or response.status_code >= 300:
                    raise PosRequestError(f"POS check failed with HTTP {response.status_code}")

                return _parse_check_response(response, items)
    except TimeoutError as exc:
        raise PosRequestError("POS request timed out") from exc
    except httpx.HTTPError as exc:
        raise PosRequestError(f"POS request transport failure: {exc}") from exc


async def _probe_auth() -> int:
    await authenticate()
    token = get_token()
    if token is None:
        raise PosAuthError("POS authentication did not store a token")
    print(f"auth OK, expires_at_unix={token.expires_at_unix}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Simphony POS client utilities")
    parser.add_argument("--probe-auth", action="store_true", help="authenticate and exit")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO)
    if args.probe_auth:
        return asyncio.run(_probe_auth())
    parser.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
