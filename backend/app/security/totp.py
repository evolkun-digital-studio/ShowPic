"""Authenticator-app codes (RFC 6238, pyotp), encrypted secrets (Fernet, cryptography) and recovery codes.

TWO_FACTOR_KEYS holds one or more Fernet keys, newest first. New secrets use the first; older ones still decrypt, so a
key can be replaced without anyone enrolling again. Lost keys = everybody enrols again.
"""

import base64
import secrets
import time

import pyotp
import segno
from cryptography.fernet import Fernet, InvalidToken, MultiFernet
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from app.core.config import settings
from app.core.errors import AppError
from app.security.context import keyed_hash

ISSUER, STEP, RECOVERY_CODES = "Drapecam", 30, 10
DEVELOPMENT = ("local", "test")


def _cipher() -> MultiFernet:
    keys = [k.strip() for k in settings.two_factor_keys.split(",") if k.strip()]
    if not keys:
        if settings.environment not in DEVELOPMENT:
            raise AppError("two_factor_unavailable", "Two-factor authentication is not configured on this server", 503)
        derived = HKDF(hashes.SHA256(), 32, None, b"drapecam-dev-two-factor").derive(settings.jwt_secret.encode())
        keys = [base64.urlsafe_b64encode(derived).decode()]
    return MultiFernet([Fernet(k) for k in keys])


def new_secret() -> tuple[str, str]:
    """(plain, encrypted)"""
    plain = pyotp.random_base32()
    return plain, _cipher().encrypt(plain.encode()).decode()


def setup(plain: str, email: str) -> dict:
    uri = pyotp.TOTP(plain).provisioning_uri(name=email, issuer_name=ISSUER)
    return {
        "secret": plain,
        "qr_svg": segno.make(uri, error="m").svg_inline(omitsize=True, border=4, dark="#16110f", light="#ffffff"),
    }


def matching_step(encrypted: str, code: str, last_step: int) -> int | None:
    """The time step the code belongs to, one step of clock drift allowed. A step at or before `last_step` was already
    used, so a code that was seen over a shoulder or intercepted cannot be used a second time."""
    try:
        totp = pyotp.TOTP(_cipher().decrypt(encrypted.encode()).decode())
    except InvalidToken as exc:
        raise AppError(
            "two_factor_unavailable", "Two-factor authentication needs attention from the Drapecam team", 503
        ) from exc
    now = int(time.time()) // STEP
    for step in (now, now - 1, now + 1):
        if step > last_step and secrets.compare_digest(totp.generate_otp(step), code):
            return step
    return None


def new_recovery_codes() -> list[str]:
    """Ten codes of 80 random bits: too many to guess, so a keyed hash is enough to store them."""
    codes = (base64.b32encode(secrets.token_bytes(10)).decode().lower() for _ in range(RECOVERY_CODES))
    return ["-".join(c[i : i + 4] for i in range(0, 16, 4)) for c in codes]


def recovery_hash(user_id, code: str) -> str:
    return keyed_hash(f"{user_id}:{code.replace('-', '').replace(' ', '').lower()}", "recovery")
