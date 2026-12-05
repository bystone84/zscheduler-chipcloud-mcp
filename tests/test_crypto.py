"""Tests for AES-CBC password encryption (Java reference parity) and log redaction."""

from __future__ import annotations

import pytest

from chipcloud_mcp.crypto import decrypt_password, encrypt_password
from chipcloud_mcp.logging_config import redact_sensitive_text


@pytest.mark.parametrize(
    ("plaintext", "expected_b64"),
    [
        # Cross-verified directly against Java javax.crypto.Cipher("AES/CBC/PKCS5Padding")
        # with KEY="1234UNICLOUDCDEF" and IV="1234UNICLOUDCDEF"
        ("admin123", "of36O1ONe9bm0+fcGGXQRg=="),
        ("Pass@2026!", "JRhFcTz1zj4pRJhAyDENCA=="),
        ("1234567890123456", "YRxYPx3lEdrAq0mKvMEEiMNKbiWVQNv1Ckb3Yi9ybKs="),
        ("中文密码", "Vgvw7RaW3bPYEHSXTAn1DQ=="),
    ],
)
def test_encrypt_password_matches_java_reference(plaintext: str, expected_b64: str) -> None:
    encrypted = encrypt_password(plaintext)
    assert encrypted == expected_b64
    assert decrypt_password(encrypted) == plaintext


def test_encrypt_password_rejects_invalid_key_or_iv() -> None:
    with pytest.raises(ValueError, match="AES key"):
        encrypt_password("secret", key="short")
    with pytest.raises(ValueError, match="AES CBC IV"):
        encrypt_password("secret", iv="short")


def test_redact_sensitive_text() -> None:
    raw = (
        "GET /v1/admin/inner/login?account=admin&password=of36O1ONe9bm0%2BfcGGXQRg%3D%3D "
        "Authorization: Bearer eyJhbGciOiJIUzUxMiJ9.abc.def"
    )
    redacted = redact_sensitive_text(raw)
    assert "of36O1ONe9bm0" not in redacted
    assert "eyJhbGciOiJIUzUxMiJ9" not in redacted
    assert "password=[REDACTED]" in redacted
    assert "Bearer [REDACTED]" in redacted
