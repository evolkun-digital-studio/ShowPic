"""Idempotent site-admin bootstrap; existing accounts keep their data and password by default."""

import os
import uuid
from dataclasses import dataclass

from email_validator import EmailNotValidError, validate_email
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.core.security import hash_password
from app.db.models import User
from app.db.session import sync_session
from app.security.permissions import STAFF


class BootstrapError(ValueError):
    """An invalid bootstrap request; messages never contain a password or hash."""


@dataclass(frozen=True)
class BootstrapResult:
    user_id: uuid.UUID
    created: bool = False
    promoted: bool = False
    password_reset: bool = False


def _validated_password(password: str | None) -> str:
    if not password or not 12 <= len(password.encode("utf-8")) <= 72:
        raise BootstrapError("Initial password must contain 12 to 72 UTF-8 bytes")
    return password


def bootstrap_admin(
    db: Session,
    *,
    email: str,
    password: str | None = None,
    name: str | None = None,
    promote_existing: bool = False,
    reset_existing_password: bool = False,
) -> BootstrapResult:
    """Use the existing highest site role, `admin`; caller owns the atomic commit/rollback.

    Admin accounts need no customer workspace. No memberships, ledger entries or signup bonuses are created.
    Repeated/concurrent bootstraps serialize per normalized email. Existing profile fields remain unchanged.
    """
    try:
        email = validate_email(email.strip(), check_deliverability=False).normalized.lower()
    except EmailNotValidError as exc:
        raise BootstrapError("Administrator email is invalid") from exc
    db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
               {"key": "admin-bootstrap:" + email})
    matches = db.scalars(select(User).where(func.lower(User.email) == email).with_for_update()).all()
    if len(matches) > 1:
        raise BootstrapError("Multiple case-insensitive email matches; resolve the duplicate accounts manually")
    if matches:
        existing = matches[0]
        if existing.site_role not in STAFF and not promote_existing:
            raise BootstrapError("Account exists; set ADMIN_PROMOTE_EXISTING=1 to authorize promotion")
        promoted = existing.site_role not in STAFF
        if reset_existing_password:
            existing.password_hash = hash_password(_validated_password(password))
        if promoted:
            existing.site_role = "admin"
        return BootstrapResult(existing.id, promoted=promoted, password_reset=reset_existing_password)

    if name is not None and len(name) > 200:
        raise BootstrapError("Administrator name must contain at most 200 characters")
    user = User(email=email, name=name, password_hash=hash_password(_validated_password(password)), site_role="admin")
    db.add(user)
    db.flush()
    return BootstrapResult(user.id, created=True)


def main() -> None:
    password = os.environ.get("ADMIN_INITIAL_PASSWORD") or os.environ.get("ADMIN_PASSWORD")
    try:
        with sync_session() as db:
            result = bootstrap_admin(
                db, email=os.environ.get("ADMIN_EMAIL", ""), password=password,
                name=os.environ.get("ADMIN_NAME"),
                promote_existing=os.environ.get("ADMIN_PROMOTE_EXISTING") == "1",
                reset_existing_password=os.environ.get("ADMIN_RESET_EXISTING_PASSWORD") == "1",
            )
    except BootstrapError as exc:
        raise SystemExit(str(exc)) from None
    except Exception:
        raise SystemExit("Administrator bootstrap failed; transaction rolled back; credentials omitted") from None
    print(f"Administrator bootstrap complete: created={result.created}, promoted={result.promoted}, "
          f"password_reset={result.password_reset}")


if __name__ == "__main__":
    main()
