from datetime import UTC, datetime
from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field, StrictBool
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.errors import AppError
from app.core.security import CurrentUser, current_user, require_role
from app.db.models import AuditLog, Workspace
from app.db.session import get_db
from app.intelligence.fashion_schema import COLORS
from app.intelligence.learning_models import CustomerStylePreference
from app.intelligence.preferences import preference_profile

router = APIRouter(prefix='/v1/workspace/style-preferences', tags=['Style preferences'])


@router.get('')
async def read_preferences(user: CurrentUser = Depends(current_user), db: AsyncSession = Depends(get_db)):
    if not settings.intelligence_enabled:
        return {'available': False}
    return await db.run_sync(lambda session: preference_profile(session, user.workspace_id))


class PreferencePatch(BaseModel):
    model_config = ConfigDict(extra='forbid')
    enabled: StrictBool
    expected_revision: int = Field(ge=1)
    colors: list[Literal[COLORS]] = Field(default_factory=list, max_length=5)


@router.patch('')
async def write_preferences(body: PreferencePatch, user: CurrentUser = Depends(require_role('owner')),
                            db: AsyncSession = Depends(get_db)):
    if not settings.intelligence_enabled:
        raise AppError('preferences_unavailable', 'Personalized styling is not activated.', 503)
    workspace = await db.get(Workspace, user.workspace_id, with_for_update=True)
    if body.enabled and not (workspace.ml_consent and workspace.ml_consent_at
                             and workspace.consent_policy_version == settings.ml_consent_policy_version):
        raise AppError('consent_required', 'Allow learning from your feedback before enabling personalization.', 409)
    row = await db.get(CustomerStylePreference, user.workspace_id)
    if row is None:
        row = CustomerStylePreference(workspace_id=user.workspace_id, revision=1, enabled=False, preferences={})
        db.add(row); await db.flush()
    if row.revision != body.expected_revision:
        raise AppError('stale_revision', 'Reload your preferences and try again.', 409)
    if body.enabled and not row.enabled:
        row.reset_at = datetime.now(UTC)
    row.enabled, row.revision = body.enabled, row.revision + 1
    row.preferences = {'colors': list(dict.fromkeys(body.colors))}
    db.add(AuditLog(workspace_id=user.workspace_id, actor_id=user.user_id, entity='style_preferences',
                    entity_id=str(user.workspace_id), action='style_preferences_changed', after={'enabled': row.enabled}))
    await db.commit()
    return await db.run_sync(lambda session: preference_profile(session, user.workspace_id))


@router.delete('')
async def reset_preferences(user: CurrentUser = Depends(require_role('owner')), db: AsyncSession = Depends(get_db)):
    if not settings.intelligence_enabled:
        from sqlalchemy import text
        if not await db.scalar(text("SELECT to_regclass('public.customer_style_preferences')")):
            return {'deleted': True}
    await db.get(Workspace, user.workspace_id, with_for_update=True)
    row = await db.get(CustomerStylePreference, user.workspace_id)
    if row is None:
        row = CustomerStylePreference(workspace_id=user.workspace_id, enabled=False, preferences={})
        db.add(row)
    else:
        row.enabled, row.preferences, row.revision = False, {}, row.revision + 1
    row.reset_at = datetime.now(UTC)
    db.add(AuditLog(workspace_id=user.workspace_id, actor_id=user.user_id, entity='style_preferences',
                    entity_id=str(user.workspace_id), action='style_preferences_deleted'))
    await db.commit()
    return {'deleted': True}
