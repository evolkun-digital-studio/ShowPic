"""What the worker does every minute for account security (task maintenance.security). Each step commits on its own and a
failing one does not stop the others. Retention is documented in docs/DRAPECAM_SECURITY_MONITORING.md."""

import json
import logging
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select, text

from app.core import mailer
from app.core.redis import SIGNALS, sync_redis
from app.db.models import User
from app.db.session import sync_session
from app.security import accounts
from app.security.context import keyed_hash
from app.security.models import SecurityNotification
from app.security.records import event_statement

log = logging.getLogger("security.jobs")
MAX_ATTEMPTS, BATCH = 5, 20
RETENTION = (  # audit_log is not here: it is kept until someone approves removing it
    "DELETE FROM login_challenges WHERE expires_at < now() - interval '1 day'",
    "DELETE FROM user_sessions WHERE coalesce(revoked_at, expires_at) < now() - interval '90 days'",
    "DELETE FROM login_events WHERE created_at < now() - interval '180 days'",
    "DELETE FROM security_notifications WHERE status <> 'pending' AND created_at < now() - interval '30 days'",
    "UPDATE user_sessions SET ip = NULL, user_agent = NULL WHERE ip IS NOT NULL AND coalesce(revoked_at, expires_at) < now() - interval '30 days'",
)
# rate_limit(key): what hitting it means. Keys that are not listed are ordinary busy use and recorded as low.
LIMITS = {
    "login": ("login_rate_limited", "medium", "Too many login attempts for one account."),
    "login-hour": ("login_rate_limited", "high", "Sustained login attempts for one account."),
    "admin-login": ("admin_login_rate_limited", "high", "Too many login attempts for an administrator address."),
    "login-ip": ("login_rate_limited", "medium", "Too many login attempts from one address."),
    "signup": ("signup_rate_limited", "low", "Repeated registrations with one email."),
    "signup-ip": ("signup_rate_limited", "medium", "Many registrations from one address."),
    "password-forgot": ("password_reset_rate_limited", "low", "Repeated password reset requests."),
    "2fa": ("2fa_rate_limited", "high", "Too many authenticator codes for one account."),
    "shoot": ("generation_rate_limited", "low", "Image generation requested faster than allowed."),
}

OTHER = ("api_rate_limited", "low", "Requests faster than the limit.")


def _owner(db, key: str):
    """Limits are counted per email, user or workspace; the event should name the account when there is one."""
    value = key.rsplit(":", 1)[-1]
    if "@" in value:
        return db.scalar(select(User.id).where(User.email == value.lower()))
    return db.execute(
        text(
            "SELECT id FROM users WHERE id::text = :v UNION ALL SELECT user_id FROM members WHERE workspace_id::text = :v "
            "AND role = 'owner' LIMIT 1"
        ),
        {"v": value},
    ).scalar()


def drain_signals(db) -> int:
    for count in range(200):
        raw = sync_redis.rpop(SIGNALS)
        if raw is None:
            return count
        signal = json.loads(raw)
        prefix = signal["key"].split(":", 1)[0]
        kind, severity, reason = LIMITS.get("shoot" if prefix.startswith("shoot") else prefix, OTHER)
        owner = _owner(db, signal["key"])
        # An address without an account is not written down
        db.execute(
            event_statement(
                kind,
                severity,
                reason,
                subject=str(owner or keyed_hash(signal["key"], "limit")),
                user_id=owner,
                details={"limit": signal["limit"], "area": prefix},
            )
        )
    return 200


def send_notifications() -> int:
    """Claimed first, sent without holding the connection, then marked. At most MAX_ATTEMPTS tries, minutes apart."""
    if not mailer.configured():
        with sync_session() as db:  # nothing to wait for; invitations return their link instead
            db.execute(text("UPDATE security_notifications SET status = 'skipped' WHERE status = 'pending'"))
        return 0
    with sync_session() as db:
        rows = db.scalars(
            select(SecurityNotification)
            .where(
                SecurityNotification.status == "pending",
                SecurityNotification.created_at
                <= func.now() - func.make_interval(0, 0, 0, 0, 0, SecurityNotification.attempts * 2),
            )
            .order_by(SecurityNotification.created_at)
            .limit(BATCH)
            .with_for_update(skip_locked=True)
        ).all()
        for row in rows:
            row.attempts += 1
            row.status = "sending"
    sent = 0
    for row in rows:
        ok = mailer.send(row.email, row.subject, row.body)
        sent += ok
        with sync_session() as db:
            found = db.get(SecurityNotification, row.id)
            found.status = "sent" if ok else "failed" if found.attempts >= MAX_ATTEMPTS else "pending"
            if ok:
                found.sent_at, found.body = datetime.now(UTC), ""  # an invitation link must not stay readable here
    return sent


def _step(name: str, work) -> int:
    try:
        with sync_session() as db:
            return work(db)
    except Exception:
        log.exception("security maintenance step failed: %s", name)
        return 0


def _clean(db) -> int:
    return sum(db.execute(text(sql)).rowcount for sql in RETENTION)


def run() -> dict:
    result = {"expired": _step("expired", accounts.end_expired), "signals": _step("signals", drain_signals)}
    # A worker that died while sending leaves the row behind; give it another chance
    _step(
        "stuck",
        lambda db: db.execute(
            text(
                "UPDATE security_notifications SET status = 'pending' WHERE status = 'sending' " "AND created_at < :t"
            ),
            {"t": datetime.now(UTC) - timedelta(minutes=15)},
        ).rowcount,
    )
    try:
        result["sent"] = send_notifications()
    except Exception:
        log.exception("security mail could not be processed")
    if sync_redis.set("security:retention", "1", nx=True, ex=3600):
        result["removed"] = _step("retention", _clean)
    return result
