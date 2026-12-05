"""Validated configuration management for ChipCloud MCP Server."""

from __future__ import annotations

from typing import Literal

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from chipcloud_mcp.crypto import DEFAULT_AES_IV, DEFAULT_AES_KEY


class ChipCloudSettings(BaseSettings):
    """Runtime settings loaded from environment variables or a local .env file."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # ------------------------------------------------------------------
    # Upstream ChipCloud endpoints
    # ------------------------------------------------------------------
    chipcloud_host: str | None = Field(
        default=None,
        description="ChipCloud platform IP or hostname (used when explicit service base URLs are not set).",
    )
    chipcloud_scheme: Literal["http", "https"] = Field(
        default="http",
        description="URL scheme used with chipcloud_host.",
    )
    chipcloud_admin_port: int = Field(
        default=18083,
        ge=1,
        le=65535,
        description="Port for admin/cluster/job service (default 18083).",
    )
    chipcloud_monitor_port: int = Field(
        default=18090,
        ge=1,
        le=65535,
        description="Port for monitor-service queue/node APIs (default 18090).",
    )
    chipcloud_configure_port: int = Field(
        default=18082,
        ge=1,
        le=65535,
        description="Port for configure queueList API (default 18082).",
    )

    chipcloud_admin_base_url: str | None = Field(
        default=None,
        description="Explicit base URL override for admin/cluster/job APIs (e.g. https://gw.example.com/admin).",
    )
    chipcloud_monitor_base_url: str | None = Field(
        default=None,
        description="Explicit base URL override for monitor-service APIs.",
    )
    chipcloud_configure_base_url: str | None = Field(
        default=None,
        description="Explicit base URL override for configure APIs.",
    )

    # ------------------------------------------------------------------
    # Upstream ChipCloud authentication
    # ------------------------------------------------------------------
    chipcloud_account: str | None = Field(
        default=None,
        description="ChipCloud login account name.",
    )
    chipcloud_password: SecretStr | None = Field(
        default=None,
        description="Plaintext ChipCloud login password (automatically AES-CBC encrypted before sending).",
    )
    chipcloud_password_encrypted: SecretStr | None = Field(
        default=None,
        description="Pre-encrypted Base64 AES-CBC password (alternative to plaintext chipcloud_password).",
    )
    chipcloud_login_type: Literal["LOCAL", "AD", "LDAP", "NIS"] = Field(
        default="LOCAL",
        description="ChipCloud authentication source: LOCAL, AD, LDAP, or NIS.",
    )
    chipcloud_token: SecretStr | None = Field(
        default=None,
        description="Optional static Bearer token. If set without credentials, login refresh is disabled.",
    )
    chipcloud_aes_key: SecretStr = Field(
        default=SecretStr(DEFAULT_AES_KEY),
        description="AES key used to encrypt login password (16/24/32 bytes).",
    )
    chipcloud_aes_iv: SecretStr = Field(
        default=SecretStr(DEFAULT_AES_IV),
        description="AES CBC IV used to encrypt login password (16 bytes).",
    )
    chipcloud_token_refresh_skew_seconds: int = Field(
        default=60,
        ge=0,
        le=3600,
        description="Proactively refresh cached token this many seconds before expiry.",
    )
    chipcloud_token_max_ttl_seconds: int = Field(
        default=3600,
        ge=30,
        le=86400 * 30,
        description="Upper cap on cached token lifetime before proactive re-login.",
    )

    # ------------------------------------------------------------------
    # Default query parameters
    # ------------------------------------------------------------------
    chipcloud_default_cluster_id: str | None = Field(
        default=None,
        description="Optional default clusterId when a caller omits cluster_id.",
    )

    # ------------------------------------------------------------------
    # HTTP Client, TLS & Resilience
    # ------------------------------------------------------------------
    chipcloud_connect_timeout: float = Field(default=5.0, gt=0, le=120)
    chipcloud_read_timeout: float = Field(default=30.0, gt=0, le=300)
    chipcloud_write_timeout: float = Field(default=10.0, gt=0, le=120)
    chipcloud_pool_timeout: float = Field(default=5.0, gt=0, le=120)
    chipcloud_max_retries: int = Field(default=3, ge=0, le=10)
    chipcloud_retry_backoff_base: float = Field(default=0.5, gt=0, le=30)
    chipcloud_max_connections: int = Field(default=100, ge=1, le=1000)
    chipcloud_max_keepalive_connections: int = Field(default=20, ge=1, le=500)
    chipcloud_verify_ssl: bool = Field(default=True)
    chipcloud_ca_bundle: str | None = Field(default=None)
    chipcloud_trust_env_proxy: bool = Field(
        default=False,
        description=(
            "Whether httpx should inherit OS HTTP_PROXY/HTTPS_PROXY environment variables. "
            "Defaults to False to prevent system proxies from hijacking intranet ChipCloud traffic."
        ),
    )

    # ------------------------------------------------------------------
    # MCP Server & Transport Settings
    # ------------------------------------------------------------------
    mcp_transport: Literal["stdio", "streamable-http"] = Field(default="stdio")
    mcp_host: str = Field(default="127.0.0.1")
    mcp_port: int = Field(default=8000, ge=1, le=65535)
    mcp_path: str = Field(default="/mcp")
    mcp_stateless_http: bool = Field(default=True)
    mcp_json_response: bool = Field(default=False)
    mcp_server_auth_token: SecretStr | None = Field(
        default=None,
        description="Optional Bearer token required by clients connecting to Streamable HTTP /mcp.",
    )
    mcp_enable_dns_rebinding_protection: bool = Field(default=False)
    mcp_allowed_hosts: str = Field(
        default="",
        description="Comma-separated allowed Host headers when DNS rebinding protection is enabled.",
    )
    mcp_allowed_origins: str = Field(
        default="",
        description="Comma-separated allowed Origin headers when DNS rebinding protection is enabled.",
    )
    mcp_cors_origins: str = Field(
        default="",
        description="Comma-separated allowed CORS origins for Streamable HTTP mode.",
    )

    # ------------------------------------------------------------------
    # Logging
    # ------------------------------------------------------------------
    chipcloud_log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = Field(
        default="INFO"
    )
    chipcloud_log_format: Literal["json", "text"] = Field(default="json")

    @field_validator(
        "chipcloud_host",
        "chipcloud_admin_base_url",
        "chipcloud_monitor_base_url",
        "chipcloud_configure_base_url",
        "chipcloud_account",
        "chipcloud_default_cluster_id",
        "chipcloud_ca_bundle",
        mode="before",
    )
    @classmethod
    def _empty_str_to_none(cls, value: object) -> object:
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @field_validator(
        "chipcloud_password",
        "chipcloud_password_encrypted",
        "chipcloud_token",
        "mcp_server_auth_token",
        mode="before",
    )
    @classmethod
    def _empty_secret_to_none(cls, value: object) -> object:
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @field_validator("mcp_path")
    @classmethod
    def _normalize_mcp_path(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned.startswith("/"):
            cleaned = f"/{cleaned}"
        return cleaned.rstrip("/") or "/mcp"

    @model_validator(mode="after")
    def _validate_endpoints_and_auth(self) -> ChipCloudSettings:
        # Validate AES key/IV sizes early to fail fast on misconfiguration.
        key_len = len(self.chipcloud_aes_key.get_secret_value().encode("utf-8"))
        iv_len = len(self.chipcloud_aes_iv.get_secret_value().encode("utf-8"))
        if key_len not in (16, 24, 32):
            raise ValueError(f"CHIPCLOUD_AES_KEY must be 16, 24, or 32 bytes (got {key_len}).")
        if iv_len != 16:
            raise ValueError(f"CHIPCLOUD_AES_IV must be exactly 16 bytes (got {iv_len}).")

        # Ensure all 3 services can resolve a URL.
        missing_urls = []
        if not self.chipcloud_admin_base_url and not self.chipcloud_host:
            missing_urls.append("CHIPCLOUD_ADMIN_BASE_URL")
        if not self.chipcloud_monitor_base_url and not self.chipcloud_host:
            missing_urls.append("CHIPCLOUD_MONITOR_BASE_URL")
        if not self.chipcloud_configure_base_url and not self.chipcloud_host:
            missing_urls.append("CHIPCLOUD_CONFIGURE_BASE_URL")
        if missing_urls:
            raise ValueError(
                "Missing upstream endpoint configuration: set CHIPCLOUD_HOST or set all of "
                f"{', '.join(missing_urls)}."
            )

        # Ensure at least one auth method is configured.
        has_credentials = bool(
            self.chipcloud_account
            and (self.chipcloud_password or self.chipcloud_password_encrypted)
        )
        has_token = bool(self.chipcloud_token)
        if not (has_credentials or has_token):
            raise ValueError(
                "Missing authentication configuration: set CHIPCLOUD_ACCOUNT with "
                "CHIPCLOUD_PASSWORD (or CHIPCLOUD_PASSWORD_ENCRYPTED), or set CHIPCLOUD_TOKEN."
            )

        return self

    @property
    def admin_base_url(self) -> str:
        if self.chipcloud_admin_base_url:
            return self.chipcloud_admin_base_url.rstrip("/")
        return f"{self.chipcloud_scheme}://{self.chipcloud_host}:{self.chipcloud_admin_port}"

    @property
    def monitor_base_url(self) -> str:
        if self.chipcloud_monitor_base_url:
            return self.chipcloud_monitor_base_url.rstrip("/")
        return f"{self.chipcloud_scheme}://{self.chipcloud_host}:{self.chipcloud_monitor_port}"

    @property
    def configure_base_url(self) -> str:
        if self.chipcloud_configure_base_url:
            return self.chipcloud_configure_base_url.rstrip("/")
        return f"{self.chipcloud_scheme}://{self.chipcloud_host}:{self.chipcloud_configure_port}"

    @property
    def has_login_credentials(self) -> bool:
        return bool(
            self.chipcloud_account
            and (self.chipcloud_password or self.chipcloud_password_encrypted)
        )

    @property
    def ssl_verify_arg(self) -> bool | str:
        if self.chipcloud_ca_bundle:
            return self.chipcloud_ca_bundle
        return self.chipcloud_verify_ssl

    @staticmethod
    def _split_csv(raw: str) -> list[str]:
        return [item.strip() for item in raw.split(",") if item.strip()]

    @property
    def allowed_hosts_list(self) -> list[str]:
        return self._split_csv(self.mcp_allowed_hosts)

    @property
    def allowed_origins_list(self) -> list[str]:
        return self._split_csv(self.mcp_allowed_origins)

    @property
    def cors_origins_list(self) -> list[str]:
        return self._split_csv(self.mcp_cors_origins)
