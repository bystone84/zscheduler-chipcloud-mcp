"""Integration tests for Streamable HTTP transport, health probes, and Bearer auth middleware."""

from __future__ import annotations

import httpx
import respx
from pydantic import SecretStr
from starlette.testclient import TestClient

from chipcloud_mcp.config import ChipCloudSettings
from chipcloud_mcp.server import create_http_app
from tests.conftest import ADMIN_BASE


def _http_settings(*, auth_token: str | None = None) -> ChipCloudSettings:
    return ChipCloudSettings(
        _env_file=None,
        chipcloud_host="10.0.66.88",
        chipcloud_account="admin",
        chipcloud_password=SecretStr("admin123"),
        mcp_transport="streamable-http",
        mcp_host="127.0.0.1",
        mcp_port=8000,
        mcp_path="/mcp",
        mcp_stateless_http=True,
        mcp_json_response=True,
        mcp_server_auth_token=SecretStr(auth_token) if auth_token else None,
        chipcloud_max_retries=0,
    )


@respx.mock
def test_healthz_and_readyz_endpoints() -> None:
    respx.get(f"{ADMIN_BASE}/v1/admin/inner/login").mock(
        return_value=httpx.Response(
            200,
            json={"remainNum": 16, "hasLicense": 1, "expireSecond": 3600, "token": "tok-ready"},
        )
    )

    app = create_http_app(_http_settings())
    with TestClient(app) as test_client:
        health = test_client.get("/healthz")
        assert health.status_code == 200
        assert health.json()["status"] == "ok"

        ready = test_client.get("/readyz")
        assert ready.status_code == 200
        assert ready.json()["status"] == "ready"
        assert ready.json()["upstream_auth"]["has_license"] == 1


@respx.mock
def test_readyz_returns_503_when_upstream_auth_fails() -> None:
    respx.get(f"{ADMIN_BASE}/v1/admin/inner/login").mock(
        return_value=httpx.Response(401, json={"message": "bad password"})
    )

    app = create_http_app(_http_settings())
    with TestClient(app) as test_client:
        ready = test_client.get("/readyz")
        assert ready.status_code == 503
        assert ready.json()["status"] == "not_ready"


def test_streamable_http_bearer_auth_and_mcp_initialize() -> None:
    app = create_http_app(_http_settings(auth_token="super-secret-mcp-key"))
    init_payload = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "initialize",
        "params": {
            "protocolVersion": "2025-03-26",
            "capabilities": {},
            "clientInfo": {"name": "pytest-client", "version": "1.0.0"},
        },
    }
    headers = {
        "Accept": "application/json, text/event-stream",
        "Content-Type": "application/json",
    }

    with TestClient(app) as test_client:
        # /healthz remains accessible without auth for K8s probes
        assert test_client.get("/healthz").status_code == 200

        # /mcp rejects missing or invalid Bearer token
        unauth = test_client.post("/mcp", json=init_payload, headers=headers)
        assert unauth.status_code == 401

        wrong = test_client.post(
            "/mcp",
            json=init_payload,
            headers={**headers, "Authorization": "Bearer wrong-key"},
        )
        assert wrong.status_code == 401

        # /mcp succeeds with valid Bearer token
        ok = test_client.post(
            "/mcp",
            json=init_payload,
            headers={**headers, "Authorization": "Bearer super-secret-mcp-key"},
        )
        assert ok.status_code == 200
        body = ok.json()
        assert body["result"]["serverInfo"]["name"] == "chipcloud-mcp"
