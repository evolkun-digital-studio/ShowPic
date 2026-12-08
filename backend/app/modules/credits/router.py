import uuid
from datetime import datetime

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.errors import AppError
from app.core.security import CurrentUser, current_user, require_role
from app.db.models import AuditLog, CreditLedger
from app.db.session import get_db
from app.modules.credits import ledger

router = APIRouter(prefix="/v1", tags=["credits"])


class LedgerEntryOut(BaseModel):
    id: uuid.UUID
    amount: int
    type: str
    ref_type: str | None
    ref_id: uuid.UUID | None
    note: str | None
    created_at: datetime


class CreditsOut(BaseModel):
    balance: int
    entries: list[LedgerEntryOut]


@router.get("/credits", response_model=CreditsOut)
async def get_credits(user: CurrentUser = Depends(current_user), db: AsyncSession = Depends(get_db)):
    # Never cached: money is always read from Postgres
    bal = await db.run_sync(lambda s: ledger.balance(s, user.workspace_id))
    rows = (
        await db.scalars(
            select(CreditLedger)
            .where(CreditLedger.workspace_id == user.workspace_id)
            .order_by(CreditLedger.created_at.desc())
            .limit(50)
        )
    ).all()
    return CreditsOut(balance=bal, entries=[LedgerEntryOut.model_validate(r, from_attributes=True) for r in rows])


class DevGrantIn(BaseModel):
    amount: int = Field(gt=0, le=1000)


@router.post("/credits/dev-grant", response_model=CreditsOut, include_in_schema=False)
async def dev_grant(
    body: DevGrantIn, user: CurrentUser = Depends(require_role("owner", "admin")), db: AsyncSession = Depends(get_db)
):
    """Local/staging only: top up credits without Stripe."""
    if settings.environment not in ("local", "staging", "test"):
        raise AppError("not_found", "Not found", 404)
    await db.run_sync(lambda s: ledger.grant(s, user.workspace_id, body.amount, note="dev grant"))
    db.add(
        AuditLog(
            workspace_id=user.workspace_id,
            actor_id=user.user_id,
            action="dev_grant",
            entity="credits",
            after={"amount": body.amount},
        )
    )
    await db.commit()
    return await get_credits(user, db)
