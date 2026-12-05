"""Structured logging configuration strictly targeting stderr with secret redaction.

In MCP stdio transport mode, stdout is exclusively reserved for JSON-RPC frames.
All diagnostic logs MUST be emitted to stderr.
"""

from __future__ import annotations

import json
import logging
import re
import sys
from datetime import UTC, datetime
from typing import Any

_SENSITIVE_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"(Bearer\s+)[A-Za-z0-9\-._~+/]+=*", re.IGNORECASE), r"\1[REDACTED]"),
    (
        re.compile(r"([?&](?:password|token|secret|key)=)[^&\s]+", re.IGNORECASE),
        r"\1[REDACTED]",
    ),
    (
        re.compile(
            r'("(?:password|token|authorization|secret|aes_key|aes_iv)"\s*:\s*")[^"]+(")',
            re.IGNORECASE,
        ),
        r"\1[REDACTED]\2",
    ),
)

_SENSITIVE_EXTRA_KEYS = frozenset(
    {
        "password",
        "password_encrypted",
        "token",
        "authorization",
        "secret",
        "aes_key",
        "aes_iv",
        "mcp_server_auth_token",
    }
)

_STANDARD_LOG_RECORD_ATTRS = frozenset(
    {
        "name",
        "msg",
        "args",
        "levelname",
        "levelno",
        "pathname",
        "filename",
        "module",
        "exc_info",
        "exc_text",
        "stack_info",
        "lineno",
        "funcName",
        "created",
        "msecs",
        "relativeCreated",
        "thread",
        "threadName",
        "processName",
        "process",
        "taskName",
        "message",
    }
)


def redact_sensitive_text(text: str) -> str:
    """Redact credentials, bearer tokens, and query secrets from log strings."""
    result = text
    for pattern, replacement in _SENSITIVE_PATTERNS:
        result = pattern.sub(replacement, result)
    return result


def _redact_extra_value(key: str, value: Any) -> Any:
    if key.lower() in _SENSITIVE_EXTRA_KEYS:
        return "[REDACTED]"
    if isinstance(value, str):
        return redact_sensitive_text(value)
    if isinstance(value, dict):
        return {k: _redact_extra_value(str(k), v) for k, v in value.items()}
    return value


class JsonStderrFormatter(logging.Formatter):
    """Formats log records as single-line JSON objects with secret redaction."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "ts": datetime.fromtimestamp(record.created, tz=UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": redact_sensitive_text(record.getMessage()),
        }

        for key, value in record.__dict__.items():
            if key not in _STANDARD_LOG_RECORD_ATTRS and not key.startswith("_"):
                payload[key] = _redact_extra_value(key, value)

        if record.exc_info:
            payload["exception"] = redact_sensitive_text(self.formatException(record.exc_info))

        return json.dumps(payload, ensure_ascii=False, default=str)


class RedactingTextFormatter(logging.Formatter):
    """Human-readable stderr log formatter with secret redaction."""

    def format(self, record: logging.LogRecord) -> str:
        return redact_sensitive_text(super().format(record))


def configure_logging(level: str = "INFO", log_format: str = "json") -> None:
    """Configure root and package loggers to write strictly to sys.stderr."""
    numeric_level = getattr(logging, level.upper(), logging.INFO)
    handler = logging.StreamHandler(sys.stderr)
    if log_format.lower() == "json":
        handler.setFormatter(JsonStderrFormatter())
    else:
        handler.setFormatter(
            RedactingTextFormatter(
                fmt="%(asctime)s %(levelname)s [%(name)s] %(message)s",
                datefmt="%Y-%m-%dT%H:%M:%S%z",
            )
        )

    root = logging.getLogger()
    root.handlers.clear()
    root.addHandler(handler)
    root.setLevel(numeric_level)

    # Keep noisy HTTP/transport libraries from leaking raw query strings (e.g., encrypted passwords)
    logging.getLogger("httpx").setLevel(max(numeric_level, logging.WARNING))
    logging.getLogger("httpcore").setLevel(max(numeric_level, logging.WARNING))
