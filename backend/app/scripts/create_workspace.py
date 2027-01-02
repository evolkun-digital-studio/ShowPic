"""Attach the first brand workspace to an existing account, without duplicating its identity."""
import argparse
import uuid
from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.models import Member, User, Workspace
from app.db.session import sync_session
from app.modules.credits import ledger


@dataclass(frozen=True)
class WorkspaceResult:
    workspace_id: uuid.UUID
    created: bool
    credits_granted: int


def ensure_workspace(db: Session, *, email: str, name: str) -> WorkspaceResult:
    """Privileged bootstrap only. Caller owns commit; concurrent/repeated calls grant the bonus once."""
    name = name.strip()
    if not name or len(name) > 200:
        raise ValueError('Workspace name must contain 1 to 200 characters')
    matches = db.scalars(select(User).where(func.lower(User.email) == email.strip().lower()).with_for_update()).all()
    if len(matches) != 1:
        raise ValueError('Exactly one existing account is required')
    user = matches[0]
    member = db.scalar(select(Member).where(Member.user_id == user.id).order_by(Member.created_at))
    if member:
        return WorkspaceResult(member.workspace_id, False, 0)
    workspace = Workspace(name=name)
    db.add(workspace)
    db.flush()
    db.add(Member(user_id=user.id, workspace_id=workspace.id, role='owner'))
    db.flush()
    credits = max(0, settings.signup_free_credits)
    if credits:
        ledger.grant(db, workspace.id, credits, note='signup bonus')
    return WorkspaceResult(workspace.id, True, credits)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--email', required=True)
    parser.add_argument('--name', required=True)
    args = parser.parse_args()
    try:
        with sync_session() as db:
            result = ensure_workspace(db, email=args.email, name=args.name)
    except Exception as exc:
        raise SystemExit(f'Workspace setup failed ({type(exc).__name__}); no credentials logged') from None
    print(f'Workspace ready: created={result.created}, starting_credits_granted={result.credits_granted}')


if __name__ == '__main__':
    main()
