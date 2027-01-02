"""The one login flow, used by password, Google and administrator sign-in alike.

identify (password or Google) -> blacklist -> account status -> 2FA challenge or enrolment -> session
Nothing before the last step gives access: a challenge only names an unfinished login and dies after five minutes or
five wrong codes. Reasons are only told to someone who has proven who they are, and never mention the blacklist.
"""

import secrets
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, func, select, update

from app.core.config import settings
from app.core.errors import AppError
from app.core.redis import rate_limit
from app.db.models import User
from app.security import accounts, policy, records, sessions, totp
from app.security.context import keyed_hash
from app.security.models import LoginChallenge, RecoveryCode, TwoFactor, UserSession
from app.security.permissions import STAFF

CHALLENGE_TTL, MAX_ATTEMPTS = timedelta(minutes=5), 5
ENROLL_TTL = timedelta(minutes=15)  # installing an app takes longer than typing a code


def unavailable() -> AppError:
    return AppError("account_unavailable", "This account cannot be used right now. Contact the Drapecam team.", 403)


def wrong_code() -> AppError:
    return AppError("invalid_code", "That code is not right. Enter the newest code from your app.", 401)


async def failed_password(db, email: str, user: User | None, surface: str) -> None:
    records.login_event(
        db,
        "login",
        success=False,
        surface=surface,
        user_id=user.id if user else None,
        email=email,
        method="password",
        reason="invalid_credentials",
    )
    await db.flush()
    rules = await policy.read(db)
    if await records.failures(db, email=email, event="login", minutes=15) >= rules.failed_login_alert:
        await records.security_event(
            db,
            "failed_logins",
            "high" if user and user.site_role in STAFF else "medium",
            "Repeated wrong passwords for one account.",
            subject=keyed_hash(email, "email"),
            user_id=user.id if user else None,
            details={"surface": surface},
        )
    await db.commit()


async def two_factor(db, user_id, *, lock=False) -> TwoFactor | None:
    return await db.get(TwoFactor, user_id, with_for_update=lock or None, populate_existing=lock)


async def ensure_usable(db, user: User, *, surface: str, method: str) -> None:
    reason = None
    if await accounts.is_blacklisted(db, user.email):
        reason = "blacklisted"
        await records.security_event(
            db,
            "blacklisted_login",
            "medium",
            "A blacklisted email tried to sign in.",
            subject=str(user.id),
            user_id=user.id,
        )
    elif (status := accounts.status_of(user)) in ("suspended", "blocked"):
        reason = status
    if reason:
        records.login_event(
            db, "login", success=False, surface=surface, user_id=user.id, email=user.email, method=method, reason=reason
        )
        await db.commit()
        raise unavailable()


async def proceed(db, user: User, *, kind: str, method: str) -> dict:
    """After the identity is proven: a session, or the challenge that stands in front of it. Commits."""
    await ensure_usable(db, user, surface=kind, method=method)
    # Asked now, not after a code was used: an invited administrator may have no workspace
    workspace = await sessions.workspace_of(db, user.id) if kind == "user" else None
    if not settings.two_factor_enabled:
        return await finish(db, user, kind=kind, method=method, mfa=False, workspace=workspace)
    enrolled = await two_factor(db, user.id)
    if enrolled and enrolled.enabled_at:
        purpose = "verify"
    elif kind == "admin" or user.site_role in STAFF or (await policy.read(db)).require_user_2fa:
        purpose = "enroll"
    else:
        return await finish(db, user, kind=kind, method=method, mfa=False, workspace=workspace)
    secret, now = secrets.token_urlsafe(32), datetime.now(UTC)
    challenge = LoginChallenge(
        id=uuid.uuid4(),
        user_id=user.id,
        secret_hash=keyed_hash(secret, "challenge"),
        kind=kind,
        purpose=purpose,
        auth_method=method,
        expires_at=now + (ENROLL_TTL if purpose == "enroll" else CHALLENGE_TTL),
    )
    db.add(challenge)
    await db.commit()
    return {"two_factor": purpose, "challenge": f"{challenge.id}.{secret}"}


async def finish(db, user: User, *, kind: str, method: str, mfa: bool, workspace: uuid.UUID | None = None) -> dict:
    if kind == "user" and workspace is None:
        workspace = await sessions.workspace_of(db, user.id)
    session, refresh = await sessions.start(db, user, kind=kind, method=method, mfa=mfa)
    await db.commit()
    return {
        "access_token": sessions.access_token(session, workspace),
        "refresh": refresh,
        "expires_at": session.expires_at,
    }


async def open_challenge(db, token: str, *, kind: str, purpose: str) -> tuple[LoginChallenge, User]:
    """Locked, so parallel guesses are counted one after the other."""
    gone = AppError("challenge_expired", "This login took too long. Start again.", 401)
    try:
        cid, secret = token.split(".", 1)
        challenge = await db.get(LoginChallenge, uuid.UUID(cid), with_for_update=True)
    except ValueError as exc:
        raise gone from exc
    if (
        challenge is None
        or challenge.used_at
        or challenge.expires_at <= datetime.now(UTC)
        or challenge.attempts >= MAX_ATTEMPTS
        or challenge.kind != kind
        or challenge.purpose != purpose
        or not secrets.compare_digest(challenge.secret_hash, keyed_hash(secret, "challenge"))
    ):
        raise gone
    user = await db.get(User, challenge.user_id)
    await ensure_usable(
        db, user, surface=kind, method=challenge.auth_method
    )  # it may have been blocked since the password
    return challenge, user


async def check_code(db, user: User, code: str, *, surface: str, recovery=True) -> bool:
    """A code from the app, or an unused recovery code. Uses it up; the caller commits. False = wrong."""
    await rate_limit(f"2fa:{user.id}", 20, 15 * 60)  # across challenges and step-ups, so restarting buys no guesses
    code = code.strip()
    found = await two_factor(db, user.id, lock=True)
    if not found or not found.enabled_at:
        return False
    digits = code.replace(" ", "")
    if digits.isascii() and digits.isdigit() and len(digits) == 6:
        if (step := totp.matching_step(found.secret, digits, found.last_step)) is not None:
            found.last_step = step
            return True
    elif recovery:
        used = await db.scalar(
            update(RecoveryCode)
            .where(
                RecoveryCode.user_id == user.id,
                RecoveryCode.code_hash == totp.recovery_hash(user.id, code),
                RecoveryCode.used_at.is_(None),
            )
            .values(used_at=func.now())
            .returning(RecoveryCode.id)
        )
        if used:
            left = await db.scalar(
                select(func.count())
                .select_from(RecoveryCode)
                .where(RecoveryCode.user_id == user.id, RecoveryCode.used_at.is_(None))
            )
            records.audit(db, "recovery_code_used", "user", user.id, actor_id=user.id, after={"left": left})
            await records.notify(
                db,
                user.email,
                "A recovery code was used",
                f"A recovery code was used to confirm a login. {left} left.",
                key=f"recovery:{used}",
            )
            return True
    return False


async def failed_code(db, user: User, *, surface: str) -> None:
    records.login_event(
        db, "2fa", success=False, surface=surface, user_id=user.id, email=user.email, mfa=True, reason="invalid_code"
    )
    await db.flush()
    rules = await policy.read(db)
    if await records.failures(db, email=user.email, event="2fa", minutes=15) >= rules.failed_2fa_alert:
        # Whoever does this already has the password
        await records.security_event(
            db,
            "failed_2fa",
            "critical" if user.site_role in STAFF else "high",
            "Repeated wrong authenticator codes after a correct password.",
            subject=str(user.id),
            user_id=user.id,
        )
        await records.notify(
            db,
            user.email,
            "Someone may know your password",
            "Several wrong authenticator codes were entered after your "
            "correct password. If this was not you, change your password.",
            key=f"2fa-fail:{user.id}:{datetime.now(UTC):%Y%m%d%H}",
        )
    await db.commit()


async def verify_challenge(db, token: str, code: str, *, kind: str) -> dict:
    challenge, user = await open_challenge(db, token, kind=kind, purpose="verify")
    if not await check_code(db, user, code, surface=kind):
        challenge.attempts += 1
        await failed_code(db, user, surface=kind)
        raise wrong_code()
    challenge.used_at = datetime.now(UTC)
    return await finish(db, user, kind=kind, method=challenge.auth_method, mfa=True)


# ---------------------------------------------------------------- enrolment
async def begin_enrolment(db, user: User) -> dict:
    """A new secret that does nothing until confirm_enrolment has seen a code made with it."""
    if not settings.two_factor_enabled:
        raise AppError("two_factor_off", "Two-factor authentication is switched off at the moment", 409)
    plain, encrypted = totp.new_secret()
    row = await two_factor(db, user.id, lock=True) or TwoFactor(user_id=user.id, last_step=0)
    row.pending_secret, row.pending_at = encrypted, datetime.now(UTC)
    db.add(row)
    await db.commit()
    return totp.setup(plain, user.email)


async def confirm_enrolment(db, user: User, code: str) -> list[str]:
    """Turns 2FA on (or moves it to the new device) and returns the recovery codes, the only time they exist readable."""
    await rate_limit(f"2fa:{user.id}", 20, 15 * 60)
    row = await two_factor(db, user.id, lock=True)
    if not row or not row.pending_secret or row.pending_at < datetime.now(UTC) - ENROLL_TTL:
        raise AppError("enrolment_expired", "This setup took too long. Start again.", 409)
    step = totp.matching_step(row.pending_secret, code.strip().replace(" ", ""), 0)
    if step is None:
        raise wrong_code()
    moved = bool(row.enabled_at)
    row.secret, row.pending_secret, row.pending_at, row.last_step, row.enabled_at = (
        row.pending_secret,
        None,
        None,
        step,
        datetime.now(UTC),
    )
    codes = await replace_recovery_codes(db, user)
    records.audit(db, "2fa_device_changed" if moved else "2fa_enabled", "user", user.id, actor_id=user.id)
    await records.notify(
        db,
        user.email,
        "Two-factor authentication is on" if not moved else "Your authenticator was changed",
        "Logging in now needs a code from your authenticator app.",
        key=f"2fa-on:{user.id}:{step}",
    )
    return codes


async def replace_recovery_codes(db, user: User) -> list[str]:
    await db.execute(delete(RecoveryCode).where(RecoveryCode.user_id == user.id))
    codes = totp.new_recovery_codes()
    db.add_all([RecoveryCode(user_id=user.id, code_hash=totp.recovery_hash(user.id, c)) for c in codes])
    return codes


async def remove_two_factor(db, user: User, *, by: uuid.UUID, reason: str | None = None) -> None:
    await db.execute(delete(RecoveryCode).where(RecoveryCode.user_id == user.id))
    await db.execute(delete(TwoFactor).where(TwoFactor.user_id == user.id))
    own = by == user.id
    records.audit(db, "2fa_disabled" if own else "2fa_reset", "user", user.id, actor_id=by, reason=reason)
    if not own:
        await sessions.revoke(db, UserSession.user_id == user.id, reason="2FA was reset", by=by)
    await records.notify(
        db,
        user.email,
        "Two-factor authentication was turned off" if own else "Your two-factor setup was reset",
        "Your account no longer asks for a code."
        if own
        else "You will be asked to set it up again at your next login.",
        key=f"2fa-off:{user.id}:{uuid.uuid4()}",
    )


async def step_up(db, user: User, session_id: uuid.UUID, *, code: str | None, password_ok: bool, surface: str) -> None:
    """Marks this session as freshly confirmed. With 2FA on, only a code counts."""
    enrolled = await two_factor(db, user.id) if settings.two_factor_enabled else None
    if enrolled and enrolled.enabled_at:
        if not code or not await check_code(db, user, code, surface=surface):
            await failed_code(db, user, surface=surface)
            raise wrong_code()
    elif not password_ok:
        await failed_password(db, user.email, user, surface)
        raise AppError("invalid_credentials", "That password is not right", 401)
    await db.execute(update(UserSession).where(UserSession.id == session_id).values(recent_auth_at=func.now()))
    await db.commit()
