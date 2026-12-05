"""Concurrency-safe Bearer token manager with AES login & proactive refresh."""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import time
from dataclasses import dataclass
from typing import Any

import httpx

from chipcloud_mcp.config import ChipCloudSettings
from chipcloud_mcp.crypto import encrypt_password
from chipcloud_mcp.models import ChipCloudAuthError, ChipCloudConnectionError

logger = logging.getLogger(__name__)

_LOGIN_PATH = "/v1/admin/inner/login"


@dataclass(frozen=True, slots=True)
class CachedToken:
    """In-memory representation of an active ChipCloud Bearer token."""

    token: str
    expires_at_monotonic: float
    remain_num: int | None = None
    has_license: int | None = None
    raw_expire_second: int | None = None
    source: str = "login"


def _extract_jwt_exp_epoch(token: str) -> float | None:
    """Best-effort extraction of `exp` claim (Unix seconds) from an unverified JWT payload."""
    parts = token.split(".")
    if len(parts) != 3:
        return None
    payload_b64 = parts[1]
    padded = payload_b64 + "=" * (-len(payload_b64) % 4)
    try:
        decoded = base64.urlsafe_b64decode(padded.encode("ascii"))
        claims = json.loads(decoded.decode("utf-8"))
    except Exception:
        return None
    exp = claims.get("exp") if isinstance(claims, dict) else None
    if isinstance(exp, (int, float)) and exp > 0:
        return float(exp)
    return None


def compute_effective_ttl_seconds(
    *,
    token: str,
    expire_second: Any,
    max_ttl_seconds: int,
    refresh_skew_seconds: int,
    now_epoch: float | None = None,
) -> float:
    """Calculate how long (seconds) a token should be cached before proactive refresh.

    Handles:
    - JWT ``exp`` claim (Unix epoch seconds) if present in the token.
    - ``expireSecond`` from ChipCloud login response: supports both relative TTL seconds
      and absolute Unix epoch seconds (e.g., ``3180502015`` in the official API doc).
    - Bounded by ``max_ttl_seconds`` and reduced by ``refresh_skew_seconds``.
    """
    now = time.time() if now_epoch is None else now_epoch
    candidates: list[float] = [float(max_ttl_seconds)]

    jwt_exp = _extract_jwt_exp_epoch(token)
    if jwt_exp is not None:
        jwt_remaining = jwt_exp - now
        if jwt_remaining > 0:
            candidates.append(jwt_remaining)

    if isinstance(expire_second, (int, float)) and expire_second > 0:
        val = float(expire_second)
        # Values > 1e9 (after Sep 2001) are treated as Unix epoch timestamps in seconds;
        # smaller positive integers are treated as relative duration in seconds.
        if val > 1_000_000_000:
            remaining = val - now
            if remaining > 0:
                candidates.append(remaining)
        else:
            candidates.append(val)

    ttl = min(candidates)
    effective = ttl - float(refresh_skew_seconds)
    # Never cache for <= 0 seconds unless the token is genuinely already expired;
    # keep a tiny floor of 5 seconds when server returns a very short TTL.
    if ttl <= 0:
        return 0.0
    return max(5.0, effective)


class TokenManager:
    """Single-flight async Bearer token manager for ChipCloud APIs."""

    def __init__(self, settings: ChipCloudSettings, http_client: httpx.AsyncClient) -> None:
        self._settings = settings
        self._http = http_client
        self._lock = asyncio.Lock()
        self._cached: CachedToken | None = None

    def _get_encrypted_password(self) -> str:
        if self._settings.chipcloud_password_encrypted is not None:
            return self._settings.chipcloud_password_encrypted.get_secret_value()
        if self._settings.chipcloud_password is not None:
            return encrypt_password(
                self._settings.chipcloud_password.get_secret_value(),
                key=self._settings.chipcloud_aes_key.get_secret_value(),
                iv=self._settings.chipcloud_aes_iv.get_secret_value(),
            )
        raise ChipCloudAuthError("No ChipCloud login password configured.")

    def _is_valid(self, cached: CachedToken | None) -> bool:
        return cached is not None and time.monotonic() < cached.expires_at_monotonic

    async def get_token(self, *, force_refresh: bool = False) -> str:
        """Return a valid Bearer token, logging in or refreshing if needed."""
        if not force_refresh and self._is_valid(self._cached):
            assert self._cached is not None
            return self._cached.token

        async with self._lock:
            # Double-check after acquiring the lock (single-flight protection).
            if not force_refresh and self._is_valid(self._cached):
                assert self._cached is not None
                return self._cached.token

            # Static token mode when login credentials are not provided.
            if not self._settings.has_login_credentials:
                if self._settings.chipcloud_token is None:
                    raise ChipCloudAuthError(
                        "Neither login credentials nor CHIPCLOUD_TOKEN is set."
                    )
                static_token = self._settings.chipcloud_token.get_secret_value()
                self._cached = CachedToken(
                    token=static_token,
                    expires_at_monotonic=float("inf"),
                    source="static",
                )
                return static_token

            cached = await self._perform_login()
            self._cached = cached
            return cached.token

    async def invalidate(self, failed_token: str) -> bool:
        """Invalidate the cached token only if it still matches ``failed_token``.

        Returns True if the token was cleared and credentials allow re-login.
        """
        async with self._lock:
            if self._cached is not None and self._cached.token == failed_token:
                self._cached = None
            return self._settings.has_login_credentials

    async def _perform_login(self) -> CachedToken:
        url = f"{self._settings.admin_base_url}{_LOGIN_PATH}"
        encrypted_pw = self._get_encrypted_password()
        params = {
            "account": self._settings.chipcloud_account or "",
            "password": encrypted_pw,
            "loginType": self._settings.chipcloud_login_type,
        }

        logger.info(
            "Authenticating with ChipCloud login API",
            extra={
                "account": self._settings.chipcloud_account,
                "login_type": self._settings.chipcloud_login_type,
                "endpoint": _LOGIN_PATH,
            },
        )

        try:
            response = await self._http.get(url, params=params)
        except httpx.TimeoutException as exc:
            raise ChipCloudConnectionError(
                f"ChipCloud login timed out at {_LOGIN_PATH}.",
                endpoint=_LOGIN_PATH,
            ) from exc
        except httpx.HTTPError as exc:
            raise ChipCloudConnectionError(
                f"Network error contacting ChipCloud login at {_LOGIN_PATH}: {exc.__class__.__name__}.",
                endpoint=_LOGIN_PATH,
            ) from exc

        if response.status_code >= 400:
            raise ChipCloudAuthError(
                f"ChipCloud login failed with HTTP {response.status_code}.",
                status_code=response.status_code,
                endpoint=_LOGIN_PATH,
            )

        try:
            data = response.json()
        except ValueError as exc:
            raise ChipCloudAuthError(
                "ChipCloud login returned non-JSON response.",
                status_code=response.status_code,
                endpoint=_LOGIN_PATH,
            ) from exc

        # Support both direct JSON body (documented) and wrapped {"data": {...}} envelopes.
        payload: dict[str, Any]
        if isinstance(data, dict) and "token" in data:
            payload = data
        elif (
            isinstance(data, dict)
            and isinstance(data.get("data"), dict)
            and "token" in data["data"]
        ):
            payload = data["data"]
        else:
            msg = None
            if isinstance(data, dict):
                msg = data.get("message") or data.get("msg") or data.get("error")
            raise ChipCloudAuthError(
                f"ChipCloud login response missing token{f': {msg}' if msg else ''}.",
                status_code=response.status_code,
                endpoint=_LOGIN_PATH,
            )

        token = payload.get("token")
        if not isinstance(token, str) or not token.strip():
            raise ChipCloudAuthError(
                "ChipCloud login returned an empty token.",
                status_code=response.status_code,
                endpoint=_LOGIN_PATH,
            )

        expire_second = payload.get("expireSecond")
        effective_ttl = compute_effective_ttl_seconds(
            token=token,
            expire_second=expire_second,
            max_ttl_seconds=self._settings.chipcloud_token_max_ttl_seconds,
            refresh_skew_seconds=self._settings.chipcloud_token_refresh_skew_seconds,
        )

        remain_num = payload.get("remainNum")
        has_license = payload.get("hasLicense")

        logger.info(
            "ChipCloud authentication succeeded",
            extra={
                "endpoint": _LOGIN_PATH,
                "ttl_seconds": round(effective_ttl, 1),
                "has_license": has_license,
                "remain_num": remain_num,
            },
        )

        return CachedToken(
            token=token,
            expires_at_monotonic=time.monotonic() + effective_ttl,
            remain_num=int(remain_num) if isinstance(remain_num, int) else None,
            has_license=int(has_license) if isinstance(has_license, int) else None,
            raw_expire_second=int(expire_second) if isinstance(expire_second, int) else None,
            source="login",
        )

    async def verify_and_get_status(self, *, force_refresh: bool = False) -> dict[str, Any]:
        """Ensure authentication succeeds and return safe, secret-free status metadata."""
        await self.get_token(force_refresh=force_refresh)
        cached = self._cached
        assert cached is not None

        expires_in: float | None = None
        if cached.expires_at_monotonic != float("inf"):
            expires_in = max(0.0, round(cached.expires_at_monotonic - time.monotonic(), 1))

        return {
            "authenticated": True,
            "auth_mode": cached.source,
            "account": self._settings.chipcloud_account,
            "login_type": self._settings.chipcloud_login_type if cached.source == "login" else None,
            "has_license": cached.has_license,
            "remain_num": cached.remain_num,
            "expires_in_seconds": expires_in,
            "endpoints": {
                "admin": self._settings.admin_base_url,
                "monitor": self._settings.monitor_base_url,
                "configure": self._settings.configure_base_url,
            },
        }
