"""Shared pytest fixtures for ChipCloud MCP Server test suite."""

from __future__ import annotations

import pytest
from pydantic import SecretStr

from chipcloud_mcp.config import ChipCloudSettings

ADMIN_BASE = "http://10.0.66.88:18083"
MONITOR_BASE = "http://10.0.66.88:18090"
CONFIGURE_BASE = "http://10.0.66.88:18082"
CLUSTER_ID = "46ab5471d7494ebd9cde5dc54ec53f88"


@pytest.fixture
def settings() -> ChipCloudSettings:
    """Create isolated test settings without reading local .env files."""
    return ChipCloudSettings(
        _env_file=None,
        chipcloud_host="10.0.66.88",
        chipcloud_account="admin",
        chipcloud_password=SecretStr("admin123"),
        chipcloud_login_type="LOCAL",
        chipcloud_max_retries=2,
        chipcloud_retry_backoff_base=0.01,
        chipcloud_connect_timeout=2.0,
        chipcloud_read_timeout=5.0,
    )
