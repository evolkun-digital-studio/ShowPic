"""Create the first site administrator from ADMIN_EMAIL and ADMIN_PASSWORD."""

import os
from email_validator import EmailNotValidError, validate_email
from sqlalchemy import select

from app.core.security import hash_password, verify_password
from app.db.models import User
from app.db.session import sync_session


def main() -> None:
    raw_email = os.environ.get("ADMIN_EMAIL", "").strip()
    password = os.environ.get("ADMIN_PASSWORD", "")
    try:
        email = validate_email(raw_email, check_deliverability=False).normalized.lower()
    except EmailNotValidError as exc:
        raise SystemExit(f"ADMIN_EMAIL is invalid: {exc}") from exc
    if not 12 <= len(password.encode("utf-8")) <= 72:
        raise SystemExit("ADMIN_PASSWORD must contain 12 to 72 UTF-8 bytes")

    with sync_session() as db:
        existing = db.scalar(select(User).where(User.email == email))
        if existing:
            if existing.site_role != "admin":
                if os.environ.get("ADMIN_PROMOTE_EXISTING") != "1":
                    raise SystemExit("Email belongs to a website user; set ADMIN_PROMOTE_EXISTING=1 to promote it")
                if not verify_password(password, existing.password_hash):
                    if os.environ.get("ADMIN_RESET_EXISTING_PASSWORD") != "1":
                        raise SystemExit("Existing account password does not match; no changes made")
                    existing.password_hash = hash_password(password)
                existing.site_role = "admin"
                print(f"Existing account promoted to site administrator: {email}")
                return
            print("Administrator already exists; no changes made")
            return
        db.add(User(email=email, password_hash=hash_password(password), site_role="admin"))
    print(f"Administrator created: {email}")


if __name__ == "__main__":
    main()
