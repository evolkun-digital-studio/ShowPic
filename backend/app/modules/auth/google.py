"""Continue with Google: the OAuth authorization-code flow, handled on the server (no Google script on the page).

/start -> Google -> /callback -> /login?google=1 -> POST /session, which continues exactly like a password login: blacklist,
account status, 2FA, session. Only who signed in waits in Redis, for two minutes under an HttpOnly cookie.

An email that already has a password account is not linked automatically. Sign-up does not verify email addresses, so
linking would let whoever registered someone else's address first keep their password on that person's account. Someone
who is logged in and confirms it is them can link Google in their settings (POST /link).
"""

import json
import logging
import secrets
import time
import uuid
from datetime import UTC, datetime
from urllib.parse import urlencode

import httpx
import jwt
from fastapi import APIRouter, Cookie, Depends, Query
from fastapi.responses import JSONResponse, RedirectResponse
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.errors import AppError
from app.core.redis import async_redis
from app.core.security import CurrentUser, current_user, hash_password
from app.db.models import User, UserIdentity
from app.db.session import get_db
from app.modules.auth.router import create_account
from app.modules.auth.session_router import ConfirmIn, LoginOut, confirmed, respond
from app.security import accounts, login, records
from app.security.context import normalize_email

router = APIRouter(prefix="/v1/auth/google", tags=["auth"])
log = logging.getLogger("auth.google")

AUTHORIZE_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
ISSUERS = {"https://accounts.google.com", "accounts.google.com"}
STATE_COOKIE, HANDOFF_COOKIE = "dc_google_state", "dc_google_handoff"
STATE_TTL, HANDOFF_TTL = 600, 120


def configured() -> bool:
    return bool(settings.google_client_id and settings.google_client_secret)


def _web(path: str) -> str:
    return f"{settings.web_base_url.rstrip('/')}{path}"


def redirect_uri() -> str:
    base = settings.public_api_base.rstrip("/")
    return f"{base if base.startswith('http') else _web(base)}/v1/auth/google/callback"


def safe_next(value: str | None) -> str | None:
    """Only same-site paths (the web app checks again before it navigates)."""
    ok = value and len(value) <= 500 and value.startswith("/") and not value.startswith(("//", "/\\"))
    return value if ok else None


def _back(**params: str | None) -> RedirectResponse:
    query = urlencode({k: v for k, v in params.items() if v})
    response = RedirectResponse(_web(f"/login?{query}"), status_code=303)
    response.delete_cookie(STATE_COOKIE, path="/")
    return response


def _set_cookie(response, name: str, value: str, ttl: int) -> None:
    response.set_cookie(name, value, max_age=ttl, path="/", httponly=True, samesite="lax",
                        secure=settings.web_base_url.startswith("https://"))


async def exchange_code(code: str) -> dict:
    """The ID token's claims. It comes straight from Google over TLS, so its signature needs no separate check
    (OpenID Connect Core 3.1.3.7); issuer, audience, expiry and nonce are checked by the caller."""
    async with httpx.AsyncClient(timeout=10) as http:
        response = await http.post(TOKEN_URL, data={
            "code": code, "client_id": settings.google_client_id, "client_secret": settings.google_client_secret,
            "redirect_uri": redirect_uri(), "grant_type": "authorization_code",
        })
        response.raise_for_status()
        return jwt.decode(response.json()["id_token"], options={"verify_signature": False})


def claims_valid(claims: dict, nonce: str) -> bool:
    return (claims.get("iss") in ISSUERS and claims.get("aud") == settings.google_client_id
            and isinstance(claims.get("exp"), int | float) and claims["exp"] > time.time()
            and claims.get("nonce") == nonce and bool(claims.get("sub"))
            and claims.get("email_verified") is True and bool(claims.get("email")))


def _picture(claims: dict) -> str | None:
    url = claims.get("picture")
    return url if isinstance(url, str) and url.startswith("https://") and len(url) <= 1000 else None


@router.get("/start")
async def start(next: str | None = Query(default=None)):
    if not configured():
        return _back(error="google_unavailable")
    state, url = await _authorize(next=safe_next(next))
    response = RedirectResponse(url, status_code=303)
    _set_cookie(response, STATE_COOKIE, state, STATE_TTL)
    return response


async def _authorize(**flow) -> tuple[str, str]:
    state, nonce = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
    await async_redis.set(f"google:state:{state}", json.dumps({"nonce": nonce, **flow}), ex=STATE_TTL)
    return state, AUTHORIZE_URL + "?" + urlencode({
        "client_id": settings.google_client_id, "redirect_uri": redirect_uri(), "response_type": "code",
        "scope": "openid email profile", "state": state, "nonce": nonce, "prompt": "select_account",
    })


@router.post("/link")
async def link(body: ConfirmIn, user: CurrentUser = Depends(current_user), db: AsyncSession = Depends(get_db)):
    """Both accounts are proven: this one by the code or password, the Google one by signing in to it."""
    if not configured():
        raise AppError("google_unavailable", "Continue with Google is not available", 503)
    await confirmed(db, user, body)
    state, url = await _authorize(next="/settings", link=str(user.user_id))
    response = JSONResponse({"url": url})
    _set_cookie(response, STATE_COOKIE, state, STATE_TTL)
    return response


async def _link(db: AsyncSession, user_id: str, claims: dict) -> RedirectResponse:
    """Google allows one Drapecam account per Google account; the unique constraint decides a race."""
    user = await db.get(User, uuid.UUID(user_id))
    taken = await db.scalar(select(UserIdentity.user_id).where(UserIdentity.provider == "google", UserIdentity.subject == claims["sub"]))
    blocked = user is None or await accounts.is_blacklisted(db, claims["email"]) or await accounts.is_blacklisted(db, user.email)
    if blocked or (taken and taken != user.id):
        outcome = "failed"
    else:
        if not taken:
            db.add(UserIdentity(user_id=user.id, provider="google", subject=claims["sub"]))
            if normalize_email(claims["email"]) == user.email:
                user.email_verified_at = user.email_verified_at or datetime.now(UTC)
            records.audit(db, "google_linked", "user", user.id, actor_id=user.id)
            await records.notify(db, user.email, "Google sign-in was added", "You can now log in with Google.", key=f"google:{claims['sub']}")
        await db.commit()
        outcome = "linked"
    response = RedirectResponse(_web(f"/settings?google={outcome}"), status_code=303)
    response.delete_cookie(STATE_COOKIE, path="/")
    return response


@router.get("/callback")
async def callback(code: str | None = None, state: str | None = None, error: str | None = None,
                   cookie_state: str | None = Cookie(default=None, alias=STATE_COOKIE),
                   db: AsyncSession = Depends(get_db)):
    if not configured():
        return _back(error="google_unavailable")
    if not state or not cookie_state or not secrets.compare_digest(state.encode(), cookie_state.encode()):
        return _back(error="google_failed")
    saved = await async_redis.getdel(f"google:state:{state}")
    if not saved:
        return _back(error="google_failed")
    flow = json.loads(saved)
    after = flow["next"]
    if error or not code:
        return _back(error="google_cancelled" if error == "access_denied" else "google_failed", next=after)
    try:
        claims = await exchange_code(code)
    except (httpx.HTTPError, jwt.PyJWTError, KeyError, ValueError):
        log.warning("Google code exchange failed")
        return _back(error="google_failed", next=after)
    if not claims_valid(claims, flow["nonce"]):
        log.warning("Google ID token rejected")
        return _back(error="google_failed", next=after)

    try:
        if flow.get("link"):
            return await _link(db, flow["link"], claims)
        user = await db.scalar(select(User).join(UserIdentity, UserIdentity.user_id == User.id).where(
            UserIdentity.provider == "google", UserIdentity.subject == claims["sub"]))
        if user is None:
            email = normalize_email(claims["email"])
            if await accounts.is_blacklisted(db, email):
                records.login_event(db, "signup", success=False, surface="user", email=email, method="google", reason="blacklisted")
                await db.commit()
                return _back(error="google_failed", next=after)
            if await db.scalar(select(User.id).where(User.email == email)):
                return _back(error="google_email_exists", next=after)
            name = (claims.get("name") or "").strip()[:200] or None
            # No usable password until the owner sets one through "Forgot password"
            user, workspace = await create_account(db, email, hash_password(secrets.token_urlsafe(32)), name,
                                                   (name or email.split("@")[0])[:200])
            user.email_verified_at = datetime.now(UTC)
            user.avatar_url = _picture(claims)
            db.add(UserIdentity(user_id=user.id, provider="google", subject=claims["sub"]))
            records.login_event(db, "signup", success=True, surface="user", user_id=user.id, method="google")
            await db.commit()
        user_id = str(user.id)
    except IntegrityError:  # the same callback twice at once; the other one created the account
        await db.rollback()
        return _back(error="google_failed", next=after)
    except SQLAlchemyError:
        await db.rollback()
        log.exception("Google sign-in could not be saved")
        return _back(error="google_failed", next=after)

    handoff = secrets.token_urlsafe(32)
    await async_redis.set(f"google:handoff:{handoff}", user_id, ex=HANDOFF_TTL)
    response = _back(google="1", next=after)
    _set_cookie(response, HANDOFF_COOKIE, handoff, HANDOFF_TTL)
    return response


@router.post("/session", response_model=LoginOut)
async def session(handoff: str | None = Cookie(default=None, alias=HANDOFF_COOKIE), db: AsyncSession = Depends(get_db)):
    user_id = await async_redis.getdel(f"google:handoff:{handoff}") if handoff else None
    user = await db.get(User, uuid.UUID(user_id)) if user_id else None
    if not user:
        raise AppError("google_failed", "Google sign-in expired. Please try again.", 400)
    response = await respond(db, await login.proceed(db, user, kind="user", method="google"))
    response.delete_cookie(HANDOFF_COOKIE, path="/")
    return response
