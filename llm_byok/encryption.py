"""Versioned encryption helpers for storing user LLM API keys.

New writes use AES-256-GCM (``v2:<base64url(nonce + ciphertext)>``).
Legacy Fernet tokens (``gAAAAA...``) remain readable via dual-read so existing
persisted API keys continue to work without forced re-encryption.
"""
import base64
import binascii
import logging
import os

from cryptography.exceptions import InvalidTag
from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from django.conf import settings

logger = logging.getLogger(__name__)

_V2_PREFIX = "v2:"
_NONCE_BYTES = 12


def _get_configured_key_material() -> str | bytes | None:
    return (
        getattr(settings, "BYOK_ENCRYPTION_KEY", None)
        or getattr(settings, "FIELD_ENCRYPTION_KEY", None)
        or os.environ.get("FIELD_ENCRYPTION_KEY")
    )


def _get_aes_key() -> bytes:
    """Return a 32-byte key for AES-256-GCM."""
    configured = _get_configured_key_material()
    if configured:
        raw = configured.encode("utf-8") if isinstance(configured, str) else configured
        try:
            decoded = base64.urlsafe_b64decode(raw)
            if len(decoded) == 32:
                return decoded
        except (binascii.Error, ValueError):
            pass
        if len(raw) == 32:
            return raw
        return HKDF(
            algorithm=hashes.SHA256(),
            length=32,
            salt=None,
            info=b"django-llm-byok-aes256gcm",
        ).derive(raw)

    logger.warning(
        "BYOK_ENCRYPTION_KEY / FIELD_ENCRYPTION_KEY is not set; deriving key from SECRET_KEY via HKDF."
    )
    return HKDF(
        algorithm=hashes.SHA256(),
        length=32,
        salt=None,
        info=b"django-llm-byok-aes256gcm",
    ).derive(settings.SECRET_KEY.encode("utf-8"))


def _get_legacy_fernet() -> Fernet:
    """Return a Fernet instance for reading legacy v1 ciphertexts."""
    configured = _get_configured_key_material()
    if configured:
        key = configured.encode("utf-8") if isinstance(configured, str) else configured
    else:
        raw_key = settings.SECRET_KEY[:32].encode("utf-8").ljust(32, b"0")
        key = base64.urlsafe_b64encode(raw_key)
    return Fernet(key)


def encrypt_api_key(plaintext: str) -> str:
    """Encrypt a plaintext API key using AES-256-GCM with a versioned prefix."""
    if not plaintext:
        return ""
    nonce = os.urandom(_NONCE_BYTES)
    aesgcm = AESGCM(_get_aes_key())
    ciphertext = aesgcm.encrypt(nonce, plaintext.encode("utf-8"), None)
    payload = base64.urlsafe_b64encode(nonce + ciphertext).decode("utf-8")
    return f"{_V2_PREFIX}{payload}"


def decrypt_api_key(token: str) -> str:
    """Decrypt a stored API key token (supports v2 AES-256-GCM and legacy Fernet)."""
    if not token:
        return ""

    if token.startswith(_V2_PREFIX):
        try:
            raw = base64.urlsafe_b64decode(token[len(_V2_PREFIX) :].encode("utf-8"))
            nonce, ciphertext = raw[:_NONCE_BYTES], raw[_NONCE_BYTES:]
            aesgcm = AESGCM(_get_aes_key())
            return aesgcm.decrypt(nonce, ciphertext, None).decode("utf-8")
        except (InvalidTag, ValueError, TypeError, binascii.Error) as exc:
            logger.error("Failed to decrypt v2 LLM API key: %s", exc)
            return ""

    try:
        return _get_legacy_fernet().decrypt(token.encode("utf-8")).decode("utf-8")
    except (InvalidToken, ValueError, TypeError) as exc:
        logger.error("Failed to decrypt legacy LLM API key: %s", exc)
        return ""
