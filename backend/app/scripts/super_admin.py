"""Server-side control of super admins. There is no other way to get the first one.

  python -m app.scripts.super_admin list
  python -m app.scripts.super_admin promote person@example.com      an existing account becomes super admin
  python -m app.scripts.super_admin reset-2fa person@example.com    lost device and recovery codes: set up again at login

promote expects an existing account (create one with app.scripts.create_admin). It changes nobody else, asks for the
address again, and is written to the audit log. Access to this command is access to the server and its database.
"""

import argparse
import sys

from sqlalchemy import delete, func, select, update

from app.db.models import User
from app.db.session import sync_session
from app.security import accounts, records
from app.security.context import normalize_email
from app.security.models import RecoveryCode, TwoFactor, UserSession
from app.security.permissions import STAFF, SUPER_ADMIN


def find(db, email: str) -> User:
    user = db.scalar(select(User).where(func.lower(User.email) == normalize_email(email)).with_for_update())
    if user is None:
        raise SystemExit("No account with this email")
    return user


def promote(db, email: str) -> str:
    user = find(db, email)
    if user.site_role == SUPER_ADMIN:
        return "This account already is a super admin; nothing changed"
    if accounts.status_of(user) != "active":
        raise SystemExit("This account is restricted, suspended or blocked. Reactivate it first.")
    before, user.site_role = user.site_role, SUPER_ADMIN
    records.audit(
        db,
        "role_changed",
        "user",
        user.id,
        reason="server command",
        before={"role": before},
        after={"role": SUPER_ADMIN},
    )
    return f"{user.email} is now a super admin. Two-factor authentication is set up at the next admin login."


def reset_two_factor(db, email: str) -> str:
    user = find(db, email)
    db.execute(delete(RecoveryCode).where(RecoveryCode.user_id == user.id))
    db.execute(delete(TwoFactor).where(TwoFactor.user_id == user.id))
    db.execute(
        update(UserSession)
        .where(UserSession.user_id == user.id, UserSession.revoked_at.is_(None))
        .values(revoked_at=func.now(), revoke_reason="2FA was reset")
    )
    records.audit(db, "2fa_reset", "user", user.id, reason="server command")
    return f"Two-factor authentication of {user.email} was reset and every session ended"


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        prog="super_admin", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("command", choices=["list", "promote", "reset-2fa"])
    parser.add_argument("email", nargs="?")
    parser.add_argument("--yes", action="store_true", help="do not ask for the address again")
    args = parser.parse_args(argv)
    with sync_session() as db:
        if args.command == "list":
            for user in db.scalars(
                select(User).where(User.site_role.in_(STAFF)).order_by(User.site_role.desc(), User.email)
            ):
                print(f"{user.site_role:12} {accounts.status_of(user):11} {user.email}")
            return
        if not args.email:
            parser.error("an email address is needed")
        if not args.yes and normalize_email(input(f"Type {args.email} again to {args.command}: ")) != normalize_email(
            args.email
        ):
            sys.exit("The addresses differ; nothing changed")
        print(promote(db, args.email) if args.command == "promote" else reset_two_factor(db, args.email))


if __name__ == "__main__":
    main()
