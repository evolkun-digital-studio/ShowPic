"""Signed, short-lived file tokens: the permission to read or write one storage key through /v1/files/{token}.

A token is a JWT (HS256, JWT_SECRET) carrying the key and a purpose ("get" or "put"); a "put" token also carries the
content type it was issued for. Expiry is rounded up to a fixed grid so the same key yields the same token (and URL)
for a few minutes, which lets the browser cache images across list refreshes.
"""

import math
import time

import jwt

from app.core.config import settings
from app.core.errors import AppError

ALGORITHM = "HS256"
PURPOSES = ("get", "put")
_EXP_GRID_SECONDS = 300


def make_file_token(key: str, purpose: str, ttl_seconds: int = 900, content_type: str | None = None) -> str:
    if purpose not in PURPOSES:
        raise ValueError(f"purpose must be one of {PURPOSES}")
    exp = math.ceil((time.time() + ttl_seconds) / _EXP_GRID_SECONDS) * _EXP_GRID_SECONDS
    payload = {"k": key, "p": purpose, "exp": exp}
    if content_type:
        payload["ct"] = content_type
    return jwt.encode(payload, settings.jwt_secret, algorithm=ALGORITHM)


def read_file_claims(token: str, purpose: str) -> dict:
    """Return the token's claims; 403 if it is malformed, expired, tampered with or issued for another purpose."""
    try:
        claims = jwt.decode(token, settings.jwt_secret, algorithms=[ALGORITHM], options={"require": ["exp"]})
    except jwt.PyJWTError as exc:
        raise AppError("invalid_file_token", "File link is invalid or has expired", 403) from exc
    if claims.get("p") != purpose or not isinstance(claims.get("k"), str):
        raise AppError("invalid_file_token", "File link is not valid for this action", 403)
    return claims


def read_file_token(token: str, purpose: str) -> str:
    return read_file_claims(token, purpose)["k"]
