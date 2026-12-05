"""Tests for TokenManager login, single-flight concurrency, TTL calculation, and invalidation."""

from __future__ import annotations

import asyncio
import base64
import json

import httpx
import pytest
import respx
from pydantic import SecretStr

from chipcloud_mcp.auth import TokenManager, compute_effective_ttl_seconds
from chipcloud_mcp.config import ChipCloudSettings
from chipcloud_mcp.crypto import encrypt_password
from chipcloud_mcp.models import ChipCloudAuthError
from tests.conftest import ADMIN_BASE


def _make_fake_jwt(exp: int) -> str:
    header = base64.urlsafe_b64encode(json.dumps({"alg": "HS512"}).encode()).rstrip(b"=").decode()
    payload = (
        base64.urlsafe_b64encode(json.dumps({"sub": "admin", "exp": exp}).encode())
        .rstrip(b"=")
        .decode()
    )
    return f"{header}.{payload}.sig"


def test_compute_effective_ttl_handles_epoch_and_relative_and_jwt() -> None:
    now = 1_760_000_000.0
    # Epoch-style expireSecond far in future (like doc's 3180502015) capped by max_ttl
    ttl = compute_effective_ttl_seconds(
        token="opaque",
        expire_second=3180502015,
        max_ttl_seconds=3600,
        refresh_skew_seconds=60,
        now_epoch=now,
    )
    assert ttl == 3540.0

    # Relative TTL smaller than max_ttl
    ttl_rel = compute_effective_ttl_seconds(
        token="opaque",
        expire_second=600,
        max_ttl_seconds=3600,
        refresh_skew_seconds=60,
        now_epoch=now,
    )
    assert ttl_rel == 540.0

    # JWT exp claim tighter than expireSecond
    jwt_tok = _make_fake_jwt(int(now) + 300)
    ttl_jwt = compute_effective_ttl_seconds(
        token=jwt_tok,
        expire_second=3180502015,
        max_ttl_seconds=3600,
        refresh_skew_seconds=60,
        now_epoch=now,
    )
    assert ttl_jwt == 240.0


@respx.mock
async def test_single_flight_login_and_encrypted_password(settings: ChipCloudSettings) -> None:
    route = respx.get(f"{ADMIN_BASE}/v1/admin/inner/login").mock(
        return_value=httpx.Response(
            200,
            json={
                "remainNum": 16,
                "hasLicense": 1,
                "expireSecond": 3180502015,
                "token": "tok-abc-123",
            },
        )
    )

    async with httpx.AsyncClient() as http:
        tm = TokenManager(settings, http)
        tokens = await asyncio.gather(*[tm.get_token() for _ in range(10)])

    assert tokens == ["tok-abc-123"] * 10
    assert route.call_count == 1

    req = route.calls[0].request
    assert req.url.params["account"] == "admin"
    assert req.url.params["loginType"] == "LOCAL"
    assert req.url.params["password"] == encrypt_password("admin123")


@respx.mock
async def test_login_failure_raises_auth_error(settings: ChipCloudSettings) -> None:
    respx.get(f"{ADMIN_BASE}/v1/admin/inner/login").mock(
        return_value=httpx.Response(401, json={"message": "invalid credentials"})
    )

    async with httpx.AsyncClient() as http:
        tm = TokenManager(settings, http)
        with pytest.raises(ChipCloudAuthError, match="HTTP 401"):
            await tm.get_token()


async def test_static_token_mode_skips_login() -> None:
    cfg = ChipCloudSettings(
        _env_file=None,
        chipcloud_host="10.0.66.88",
        chipcloud_token=SecretStr("pre-issued-token"),
    )
    async with httpx.AsyncClient() as http:
        tm = TokenManager(cfg, http)
        token = await tm.get_token()
        status = await tm.verify_and_get_status()
        can_relogin = await tm.invalidate(token)

    assert token == "pre-issued-token"
    assert status["auth_mode"] == "static"
    assert status["authenticated"] is True
    assert "pre-issued-token" not in json.dumps(status)
    assert can_relogin is False
