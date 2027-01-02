"""Free trials: who gets one, what it allows, and which popup its owner sees.

A trial is one workspace_trials row written with the account. Its dates and credits never change afterwards, whatever
an administrator configures later. Free workspaces without a row are older than trials: they never expire and have no
feature limits. workspaces.plan stays the one record of a paid plan; credits stay in the ledger.

Nothing here may stop someone signing up, logging in or generating because migration 0036 has not run: reads run in
a savepoint and fall back to the defaults.
"""

import hashlib
import logging
import math
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from pydantic import ValidationError
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.core.security import CurrentUser, decode_token
from app.db.models import CreditLedger, PopupEvent, Shoot, SubscriptionSettings, Workspace, WorkspaceTrial
from app.modules.credits import ledger
from app.modules.subscriptions.config import Config, Content, default_config

log = logging.getLogger("subscriptions")
UNPAID = "free"
INTERNAL = "system"


async def published_config(db: AsyncSession) -> Config:
    try:
        async with db.begin_nested():
            stored = await db.scalar(select(SubscriptionSettings.published).where(SubscriptionSettings.id == 1))
        return Config.model_validate(stored) if stored else default_config()
    except (SQLAlchemyError, ValidationError):
        log.warning("subscription settings could not be read; using the defaults")
        return default_config()


async def find_trial(db: AsyncSession, workspace_id) -> WorkspaceTrial | None:
    try:
        async with db.begin_nested():
            return await db.get(WorkspaceTrial, workspace_id)
    except SQLAlchemyError:
        log.warning("trials could not be read; migration 0036 may be missing")
        return None


# ---------------------------------------------------------------- starting a trial
async def start_trial(db: AsyncSession, workspace: Workspace, email: str) -> None:
    """Called once, in the transaction that creates the account. The row's primary key makes a second grant impossible."""
    trial = (await published_config(db)).trial
    if not trial.enabled or email.rsplit("@", 1)[-1].lower() in trial.blocked_domains:
        return
    now = datetime.now(UTC)
    try:
        async with db.begin_nested():
            db.add(WorkspaceTrial(workspace_id=workspace.id, started_at=now, ends_at=now + timedelta(days=trial.days),
                                  credits_granted=trial.credits))
            await db.flush()
    except IntegrityError:
        return
    except SQLAlchemyError:
        log.warning("trial was not recorded; migration 0036 may be missing")
    if trial.credits > 0:
        await db.run_sync(lambda s: ledger.grant(s, workspace.id, trial.credits, note="signup bonus"))


# ---------------------------------------------------------------- what a trial allows
async def require(db: AsyncSession, user: CurrentUser, feature: str, *, creating: bool = True, tool: str | None = None,
                  style: str | None = None, model=None) -> None:
    """Refuse what this workspace's trial does not include. Work that already exists stays available after expiry:
    callers that only hand over finished images pass creating=False."""
    if await db.scalar(select(Workspace.plan).where(Workspace.id == user.workspace_id)) != UNPAID:
        return
    row = await find_trial(db, user.workspace_id)
    if row is None:
        return
    trial = (await published_config(db)).trial
    if creating and trial.block_after_expiry and datetime.now(UTC) >= row.ends_at:
        raise AppError("trial_expired", "Your free trial has ended. Upgrade to keep creating.", 402,
                       {"ended_at": row.ends_at.isoformat()})
    allowed = tool in trial.tools if feature == "tools" and trial.tools is not None else getattr(trial, feature, True) is not False
    if allowed and feature == "photoshoots":
        if trial.styles is not None and style not in trial.styles:
            raise AppError("not_in_trial", "This style is not part of the free trial. Choose another one or upgrade.", 402)
        if trial.models is not None and model is not None and model not in trial.models:
            raise AppError("not_in_trial", "This model is not part of the free trial. Choose another one or upgrade.", 402)
    if not allowed:
        raise AppError("not_in_trial", "This is not part of the free trial. Upgrade to use it.", 402, {"feature": feature})


# ---------------------------------------------------------------- the popup
@dataclass
class Popup:
    state: str
    group: str
    content: Content
    numbers: dict
    config: Config


def session_id(token: str) -> str:
    """Names one login without storing anything that could be used to log in."""
    return hashlib.sha256(str(decode_token(token)["sid"]).encode()).hexdigest()[:40]


def moment(session: str, shoot_id: uuid.UUID | None) -> str:
    """What an event belongs to: one login, or the images of one generation."""
    return f"shoot:{shoot_id.hex}" if shoot_id else session


async def _shown(db: AsyncSession, user: CurrentUser, key: str) -> bool:
    return bool(await db.scalar(select(PopupEvent.id).where(
        PopupEvent.user_id == user.user_id, PopupEvent.session == key, PopupEvent.kind == "impression").limit(1)))


async def _seen(db: AsyncSession, user: CurrentUser) -> datetime | None:
    return await db.scalar(select(func.max(PopupEvent.created_at)).where(
        PopupEvent.user_id == user.user_id, PopupEvent.kind == "impression",
        PopupEvent.session.not_like("shoot:%")))  # reminders do not count against the login popup's frequency


async def _reminder_due(db: AsyncSession, user: CurrentUser, shoot_id: uuid.UUID) -> bool:
    """Once per generation, and only for this workspace's own images that are ready."""
    shoot = await db.get(Shoot, shoot_id)
    return bool(shoot and shoot.workspace_id == user.workspace_id and shoot.status == "done"
                and not await _shown(db, user, moment("", shoot_id)))


async def popup_for(db: AsyncSession, user: CurrentUser, session: str, shoot_id: uuid.UUID | None = None) -> Popup | None:
    """The popup this login should see now, or with shoot_id the credits left after that generation; or None."""
    config = await published_config(db)
    display = config.display
    if not display.enabled:
        return None
    if await db.scalar(select(Workspace.plan).where(Workspace.id == user.workspace_id)) != UNPAID:
        return None
    now = datetime.now(UTC)
    last = await _seen(db, user)
    if shoot_id:
        if not display.after_generation or not await _reminder_due(db, user, shoot_id):
            return None
    elif last is not None:
        if display.frequency == "first_login":
            return None
        if display.frequency == "session" and await _shown(db, user, session):
            return None
        days = {"daily": 1, "custom": display.every_days}.get(display.frequency)
        if days and last > now - timedelta(days=days):
            return None

    trial = await find_trial(db, user.workspace_id)
    balance = await db.run_sync(lambda s: ledger.balance(s, user.workspace_id))
    if trial and now >= trial.ends_at:
        state = "expired"
    elif balance <= 0:
        state = "exhausted"
    else:
        state = "new" if trial and last is None and balance >= trial.credits_granted else "trial"
    group = state if trial else "existing"
    promotion = None if shoot_id else next((p for p in config.promotions if p.enabled and p.starts_at <= now < p.ends_at and group in p.groups), None)
    if promotion is None and group not in display.groups:
        return None
    if shoot_id and state in ("new", "trial"):
        state = "reminder"  # with no credits or days left, those popups say it better

    received = await db.scalar(select(func.coalesce(func.sum(CreditLedger.amount), 0)).where(
        CreditLedger.workspace_id == user.workspace_id, CreditLedger.type.in_(("grant", "purchase", "refund", "adjust"))))
    numbers = {
        "credits": max(0, balance), "credits_total": max(int(received), balance, 0),
        "trial_credits": trial.credits_granted if trial else None,
        "trial_days": (trial.ends_at - trial.started_at).days if trial else None,
        "days_left": max(0, math.ceil((trial.ends_at - now).total_seconds() / 86400)) if trial else None,
    }
    content = promotion.content if promotion else getattr(config.contents, state)
    return Popup(state, group, content, numbers, config)


def included(config: Config, limited: bool = True) -> dict[str, bool]:
    """Which feature lines may be shown: never something the trial does not include."""
    t = config.trial
    if not limited:
        return dict.fromkeys(("photoshoots", "uploads", "downloads", "tools", "models", "styles", "gallery"), True)
    return {"photoshoots": t.photoshoots, "uploads": t.uploads, "downloads": t.downloads, "gallery": True,
            "tools": t.tools is None or bool(t.tools), "styles": t.photoshoots and (t.styles is None or bool(t.styles)),
            "models": t.photoshoots and (t.models is None or bool(t.models))}


async def claim(db: AsyncSession, user: CurrentUser, session: str, device: str, shoot_id: uuid.UUID | None = None) -> bool:
    """Count one impression, or say no. Unless it is shown on every visit, two tabs or a refresh cannot repeat it."""
    await db.execute(text("SELECT pg_advisory_xact_lock(hashtext(:k))"), {"k": f"popup:{user.user_id}"})
    popup = await popup_for(db, user, session, shoot_id)
    if popup is None:
        return False
    db.add(PopupEvent(user_id=user.user_id, workspace_id=user.workspace_id, kind="impression", state=popup.state,
                      device=device, session=moment(session, shoot_id)))
    await db.commit()
    return True


async def set_plan(db: AsyncSession, workspace: Workspace, plan: str) -> None:
    """The one place a plan changes (an administrator today, a payment provider's webhook later). The caller commits."""
    first = workspace.plan == UNPAID and plan != UNPAID
    workspace.plan = plan
    if first and not await db.scalar(select(PopupEvent.id).where(
            PopupEvent.workspace_id == workspace.id, PopupEvent.kind == "converted").limit(1)):
        db.add(PopupEvent(workspace_id=workspace.id, kind="converted"))
