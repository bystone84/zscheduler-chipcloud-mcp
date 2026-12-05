"""AES-CBC password encryption matching ChipCloud API specification (Section 6.1.3).

Java reference algorithm:
  Cipher.getInstance("AES/CBC/PKCS5Padding")
  KEY = "1234UNICLOUDCDEF" (16 bytes)
  IV  = "1234UNICLOUDCDEF" (16 bytes)
  Output: Base64(AES_CBC_Encrypt(UTF-8(password)))

Note: In Java JCA, "AES/CBC/PKCS5Padding" uses 16-byte (128-bit) PKCS#7 padding
because AES has a 128-bit block size. `cryptography`'s `PKCS7(128)` is byte-for-byte
identical.
"""

from __future__ import annotations

import base64

from cryptography.hazmat.primitives import padding
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

DEFAULT_AES_KEY = "1234UNICLOUDCDEF"
DEFAULT_AES_IV = "1234UNICLOUDCDEF"
_VALID_AES_KEY_LENGTHS = (16, 24, 32)
_AES_BLOCK_BYTES = 16
_AES_BLOCK_BITS = 128


def _validate_key_and_iv(key: bytes, iv: bytes) -> None:
    if len(key) not in _VALID_AES_KEY_LENGTHS:
        raise ValueError(f"AES key must be 16, 24, or 32 bytes (got {len(key)} bytes).")
    if len(iv) != _AES_BLOCK_BYTES:
        raise ValueError(f"AES CBC IV must be exactly 16 bytes (got {len(iv)} bytes).")


def encrypt_password(
    plaintext: str,
    key: str = DEFAULT_AES_KEY,
    iv: str = DEFAULT_AES_IV,
) -> str:
    """Encrypt a plaintext ChipCloud login password into a Base64 string.

    Args:
        plaintext: Raw user password (UTF-8 encoded before encryption).
        key: AES encryption key string (default: ``1234UNICLOUDCDEF``).
        iv: 16-byte CBC initialization vector string (default: ``1234UNICLOUDCDEF``).

    Returns:
        Base64-encoded ciphertext matching ChipCloud's Java reference implementation.
    """
    key_bytes = key.encode("utf-8")
    iv_bytes = iv.encode("utf-8")
    _validate_key_and_iv(key_bytes, iv_bytes)

    padder = padding.PKCS7(_AES_BLOCK_BITS).padder()
    padded = padder.update(plaintext.encode("utf-8")) + padder.finalize()

    cipher = Cipher(algorithms.AES(key_bytes), modes.CBC(iv_bytes))
    encryptor = cipher.encryptor()
    ciphertext = encryptor.update(padded) + encryptor.finalize()
    return base64.b64encode(ciphertext).decode("ascii")


def decrypt_password(
    encrypted_b64: str,
    key: str = DEFAULT_AES_KEY,
    iv: str = DEFAULT_AES_IV,
) -> str:
    """Decrypt a Base64 AES-CBC encrypted password (utility for verification/testing)."""
    key_bytes = key.encode("utf-8")
    iv_bytes = iv.encode("utf-8")
    _validate_key_and_iv(key_bytes, iv_bytes)

    ciphertext = base64.b64decode(encrypted_b64)
    cipher = Cipher(algorithms.AES(key_bytes), modes.CBC(iv_bytes))
    decryptor = cipher.decryptor()
    padded = decryptor.update(ciphertext) + decryptor.finalize()

    unpadder = padding.PKCS7(_AES_BLOCK_BITS).unpadder()
    plaintext_bytes = unpadder.update(padded) + unpadder.finalize()
    return plaintext_bytes.decode("utf-8")
