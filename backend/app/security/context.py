"""Who is asking: client address, browser and the request id that ties log lines, audit rows and events together."""

import hashlib
import hmac
import re
import uuid
from contextvars import ContextVar
from dataclasses import dataclass

from fastapi import Request

from app.core.config import settings

_REQUEST_ID = re.compile(r"^[A-Za-z0-9._-]{1,64}$")


@dataclass(frozen=True)
class Client:
    request_id: str | None = None
    ip: str | None = None
    user_agent: str | None = None
    ip_trusted: bool = False  # only then may limits be counted per address


_client: ContextVar[Client | None] = ContextVar("client", default=None)


def client() -> Client:
    return _client.get() or Client()


def set_client(request: Request) -> Client:
    """X-Forwarded-For is only believed for the number of proxies we run ourselves: a visitor can write the rest."""
    rid = request.headers.get("X-Request-ID") or ""
    ip, hops = request.client.host if request.client else None, settings.trusted_proxy_hops
    forwarded = [p.strip() for p in request.headers.get("X-Forwarded-For", "").split(",") if p.strip()]
    trusted = bool(hops and len(forwarded) >= hops)
    if trusted:
        ip = forwarded[-hops]
    found = Client(
        rid if _REQUEST_ID.match(rid) else uuid.uuid4().hex,
        (ip or "")[:45] or None,
        request.headers.get("User-Agent", "")[:300] or None,
        trusted,
    )
    _client.set(found)
    return found


def normalize_email(email: str) -> str:
    """Case and surrounding space only. Dots and +tags stay: providers differ on whether they mean the same person."""
    return email.strip().lower()


def keyed_hash(value: str, purpose: str) -> str:
    """For high-entropy secrets and for looking addresses up without storing them readable."""
    return hmac.new(settings.jwt_secret.encode(), f"{purpose}:{value}".encode(), hashlib.sha256).hexdigest()
