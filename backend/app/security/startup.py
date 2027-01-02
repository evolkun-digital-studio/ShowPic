"""Refuses to start a production API with settings that would make the security system decorative."""

import logging

from app.core.config import settings
from app.security.totp import DEVELOPMENT

log = logging.getLogger("security")


def problems() -> list[str]:
    found = []
    if (
        settings.jwt_secret in ("", "dev-secret-change-me", "change-me-to-a-long-random-string")
        or len(settings.jwt_secret.encode()) < 32
    ):
        found.append("JWT_SECRET must be a random value of at least 32 bytes")
    if not settings.two_factor_enabled:
        found.append("TWO_FACTOR_ENABLED is false: a stolen administrator password is enough to get in")
    if not settings.two_factor_keys:
        found.append("TWO_FACTOR_KEYS is empty: nobody can set up or use two-factor authentication")
    return found


def check_configuration() -> None:
    found = problems()
    if settings.environment == "production" and found:
        raise RuntimeError("Unsafe configuration: " + "; ".join(found))
    if settings.environment not in DEVELOPMENT:
        for problem in found:
            log.warning("unsafe configuration: %s", problem)
