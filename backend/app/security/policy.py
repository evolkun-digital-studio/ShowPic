"""Authentication policy a super admin can change. Administrator 2FA is not here on purpose: it cannot be turned off."""

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from app.security.models import SecuritySettings


class Policy(BaseModel):
    model_config = ConfigDict(extra="ignore")
    require_user_2fa: bool = False
    user_session_days: int = Field(default=30, ge=1, le=90)
    admin_session_hours: int = Field(default=8, ge=1, le=24)
    admin_idle_minutes: int = Field(default=30, ge=5, le=240)
    failed_login_alert: int = Field(default=5, ge=3, le=50)  # wrong passwords in 15 minutes
    failed_2fa_alert: int = Field(default=5, ge=3, le=50)


async def read(db) -> Policy:
    """Asked several times during one login: remembered for this database session, which lives for one request."""
    if "policy" not in db.info:
        config = await db.scalar(select(SecuritySettings.config).where(SecuritySettings.id == 1))
        db.info["policy"] = Policy.model_validate(config or {})
    return db.info["policy"]
