"""Tests for ChipCloudSettings validation and datetime parsing helpers."""

from __future__ import annotations

import pytest
from pydantic import SecretStr, ValidationError

from chipcloud_mcp.config import ChipCloudSettings
from chipcloud_mcp.models import ChipCloudValidationError, parse_epoch_millis


def test_settings_default_ports_from_host() -> None:
    cfg = ChipCloudSettings(
        _env_file=None,
        chipcloud_host="10.0.66.88",
        chipcloud_account="admin",
        chipcloud_password=SecretStr("secret"),
    )
    assert cfg.admin_base_url == "http://10.0.66.88:18083"
    assert cfg.monitor_base_url == "http://10.0.66.88:18090"
    assert cfg.configure_base_url == "http://10.0.66.88:18082"
    assert cfg.has_login_credentials is True


def test_settings_explicit_gateway_base_urls_override_host() -> None:
    cfg = ChipCloudSettings(
        _env_file=None,
        chipcloud_admin_base_url="https://gw.example.com/admin/",
        chipcloud_monitor_base_url="https://gw.example.com/monitor/",
        chipcloud_configure_base_url="https://gw.example.com/configure/",
        chipcloud_token=SecretStr("static-jwt"),
    )
    assert cfg.admin_base_url == "https://gw.example.com/admin"
    assert cfg.monitor_base_url == "https://gw.example.com/monitor"
    assert cfg.configure_base_url == "https://gw.example.com/configure"
    assert cfg.has_login_credentials is False


def test_settings_missing_endpoint_or_auth_fails_fast() -> None:
    with pytest.raises(ValidationError, match="Missing upstream endpoint"):
        ChipCloudSettings(
            _env_file=None,
            chipcloud_token=SecretStr("tok"),
        )

    with pytest.raises(ValidationError, match="Missing authentication"):
        ChipCloudSettings(
            _env_file=None,
            chipcloud_host="10.0.66.88",
        )


def test_parse_epoch_millis() -> None:
    assert parse_epoch_millis(None, "start_time") is None
    assert parse_epoch_millis(1757412172423, "start_time") == 1757412172423
    assert parse_epoch_millis(1757412172, "start_time") == 1757412172000
    assert parse_epoch_millis("1757412172423", "start_time") == 1757412172423
    assert parse_epoch_millis("2025-09-10T00:00:00Z", "start_time") == 1757462400000

    with pytest.raises(ChipCloudValidationError):
        parse_epoch_millis("not-a-date", "start_time")


def test_settings_disables_env_proxy_by_default_and_loads_custom_env_file(
    tmp_path: object,
) -> None:
    from pathlib import Path

    assert isinstance(tmp_path, Path)
    env_file = tmp_path / "chipcloud.env"
    env_file.write_text(
        "CHIPCLOUD_HOST=10.0.66.99\n"
        "CHIPCLOUD_TOKEN=offline-static-token\n"
        "CHIPCLOUD_DEFAULT_CLUSTER_ID=cluster-offline-01\n",
        encoding="utf-8",
    )

    cfg = ChipCloudSettings(_env_file=str(env_file))
    assert cfg.chipcloud_trust_env_proxy is False
    assert cfg.admin_base_url == "http://10.0.66.99:18083"
    assert cfg.chipcloud_default_cluster_id == "cluster-offline-01"
