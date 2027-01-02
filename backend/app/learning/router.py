"""Feedback for a workspace's own finished image, gated by the switch and explicit workspace consent."""

import uuid
from datetime import UTC, datetime
from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field, StrictInt, model_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from app.core.config import settings
from app.core.errors import AppError, not_found
from app.core.redis import rate_limit
from app.core.security import CurrentUser, current_user
from app.db.models import CorrectionOutcome, GenerationFeedback, Output, OutputAttempt, Shoot
from app.db.session import get_db
from app.learning import catalogue, corrections, runtime

router = APIRouter(prefix="/v1/shoots", tags=["feedback"])
Signal = Literal["like", "dislike", "incorrect_garment", "wrong_colour", "incorrect_logo", "wrong_sleeves",
                 "incorrect_fit", "poor_outfit", "unnatural_body", "unrealistic_fabric", "poor_lighting", "blurry"]


COMMENT_MAX = 1000


class FeedbackIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    signals: list[Signal] = Field(max_length=12)
    # Left out = the saved comment stays (a button was clicked); null or blank = remove it. A rating is not required.
    comment: str | None = None
    expected_redo_count: StrictInt = Field(ge=0)

    @model_validator(mode="after")
    def consistent(self):
        if len(set(self.signals)) != len(self.signals) or ("like" in self.signals and len(self.signals) != 1):
            raise ValueError("Use one consistent rating without duplicates")
        if self.signals and "like" not in self.signals and "dislike" not in self.signals:
            raise ValueError("Problem ratings must include dislike")
        if self.comment is not None:
            # control characters have no meaning in a comment, and PostgreSQL refuses NUL
            text = "".join(c for c in self.comment.replace("\r\n", "\n") if c >= " " or c in "\n\t").strip()
            if len(text) > COMMENT_MAX:
                raise ValueError(f"Written feedback is limited to {COMMENT_MAX} characters")
            self.comment = text or None
        return self


class OutcomeIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    answer: Literal["yes", "partially", "no"]
    expected_redo_count: StrictInt = Field(ge=0)


async def own_image(db, user, shoot_id, output_id, *, lock=False):
    shoot = await db.scalar(select(Shoot).where(Shoot.id == shoot_id, Shoot.workspace_id == user.workspace_id))
    if shoot is None:
        raise not_found("Shoot")
    query = select(Output).where(Output.id == output_id, Output.shoot_id == shoot.id,
                                 Output.workspace_id == user.workspace_id)
    if lock:
        query = query.with_for_update()
    output = await db.scalar(query)
    if output is None:
        raise not_found("Output")
    return shoot, output


def current_outcome(db, output):
    """The corrected regeneration that made the version shown now, if there was one."""
    return db.scalar(
        select(CorrectionOutcome).join(OutputAttempt, OutputAttempt.id == CorrectionOutcome.after_attempt_id)
        .where(CorrectionOutcome.output_id == output.id, OutputAttempt.outcome == "current")
    )  # fmt: skip


def saved_state(db, shoot, output) -> dict:
    """What the page shows: this version's own feedback, what the next version will correct, and the last result."""
    row = db.scalar(select(GenerationFeedback).where(
        GenerationFeedback.output_id == output.id, GenerationFeedback.source == "explicit",
        GenerationFeedback.workspace_id == output.workspace_id,
        GenerationFeedback.image_version == runtime.image_version(output),
    ).execution_options(populate_existing=True))  # fmt: skip
    applied, issues = corrections.current(db, output.id, workspace_id=output.workspace_id)
    reads = shoot.tool == "photoshoot"  # the other tools build their own request, without corrections
    interpreted = applied.corrections if applied is not None and applied.corrections_status == "ready" else None
    restorable = db.scalar(select(GenerationFeedback.id).where(
        GenerationFeedback.output_id == output.id, GenerationFeedback.undo.is_not(None),
        GenerationFeedback.source == "explicit").limit(1))  # fmt: skip
    outcome = current_outcome(db, output)
    rating_fields = {}
    if settings.intelligence_enabled:
        from app.intelligence.learning_models import FeedbackRating
        rating = db.scalar(select(FeedbackRating).where(FeedbackRating.output_id == output.id,
            FeedbackRating.workspace_id == output.workspace_id, FeedbackRating.image_version == runtime.image_version(output)))
        rating_fields = {'rating_available': True, 'stars': rating.stars if rating else None,
                         'preferred': rating.preferred if rating else False}
    return {
        **rating_fields,
        "available": True, "needs_consent": False, "signals": row.signals if row else [],
        "comment": row.comment if row else None,
        "corrects": reads,
        "status": applied.corrections_status if applied is not None else "none",
        "corrections": {
            "issues": [{**i, "label": catalogue.LABEL[i["category"]]} for i in issues],
            "preserve_unrelated_details": True,
            "not_applied": [catalogue.PROTECTED[p] for p in (interpreted or {}).get("not_applied", [])
                            if p in catalogue.PROTECTED],
        } if reads else None,
        "has_feedback": bool(applied is not None and (applied.signals or applied.comment)),
        "restorable": restorable is not None,
        "outcome": {
            "issues": list(dict.fromkeys(catalogue.LABEL[i["category"]] for i in outcome.issues
                                         if i.get("category") in catalogue.LABEL)),
            "checks": {k: v["verdict"] for k, v in outcome.checks.items()}, "answer": outcome.answer,
        } if outcome is not None else None,
    }  # fmt: skip


@router.get("/{shoot_id}/outputs/{output_id}/feedback")
async def get_feedback(
    shoot_id: uuid.UUID, output_id: uuid.UUID,
    user: CurrentUser = Depends(current_user), db: AsyncSession = Depends(get_db),
):
    shoot, output = await own_image(db, user, shoot_id, output_id)
    allowed = await db.run_sync(lambda s: runtime.context(s, user.workspace_id))
    if not shoot.Apparel_id or not output.image_key or output.status not in ("ready", "needs_review"):
        return {"available": False, "needs_consent": False, "signals": []}
    if not allowed:
        # The switch is on and only the owner's agreement is missing: the page can ask for it
        on = await db.run_sync(runtime.switched_on)
        return {"available": False, "needs_consent": on, "signals": []}
    return await db.run_sync(lambda s: saved_state(s, shoot, output))


@router.put("/{shoot_id}/outputs/{output_id}/feedback")
async def put_feedback(
    shoot_id: uuid.UUID, output_id: uuid.UUID, body: FeedbackIn,
    user: CurrentUser = Depends(current_user), db: AsyncSession = Depends(get_db),
):
    await rate_limit(f"feedback:{user.workspace_id}", settings.feedback_rate_limit_per_minute)
    shoot, output = await own_image(db, user, shoot_id, output_id, lock=True)
    if output.redo_count != body.expected_redo_count:
        raise AppError("stale_image", "This image was regenerated. Refresh it before rating.", 409)
    if output.status not in ("ready", "needs_review") or not output.image_key:
        raise AppError("output_not_ready", "Only finished images can be rated", 409)
    comment = body.comment if "comment" in body.model_fields_set else runtime.KEEP_COMMENT
    saved = await db.run_sync(
        lambda s: runtime.record(s, shoot, output, body.signals, comment=comment, user_id=user.user_id)
    )
    if not saved:
        raise AppError("learning_unavailable", "Feedback requires self-learning to be on and workspace consent in Settings.", 409)
    if settings.intelligence_enabled:
        from app.intelligence.learning_models import FeedbackRating
        rating = await db.scalar(select(FeedbackRating).where(FeedbackRating.output_id == output_id,
            FeedbackRating.image_version == runtime.image_version(output)))
        if rating:
            rating_label = (True if rating.preferred or rating.stars is not None and rating.stars >= 4 else
                            False if rating.stars is not None and rating.stars <= 2 else None)
            if rating_label != saved.label:
                rating.stars, rating.preferred, rating.revision = None, False, rating.revision + 1
    return await _committed(db, shoot, output, [saved])


class RatingIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    stars: StrictInt | None = Field(default=None, ge=1, le=5)
    preferred: bool | None = None
    expected_redo_count: StrictInt = Field(ge=0)

    @model_validator(mode='after')
    def changed_field(self):
        if not {'stars', 'preferred'} & self.model_fields_set:
            raise ValueError('Choose a rating or a preferred image')
        return self


@router.post('/{shoot_id}/outputs/{output_id}/feedback/rating')
async def rate_image(shoot_id: uuid.UUID, output_id: uuid.UUID, body: RatingIn,
                     user: CurrentUser = Depends(current_user), db: AsyncSession = Depends(get_db)):
    if not settings.intelligence_enabled:
        raise AppError('ratings_unavailable', 'Additional image ratings are not activated.', 503)
    from app.intelligence.events import capture_output
    from app.intelligence.learning_models import FeedbackRating
    await rate_limit(f'feedback:{user.workspace_id}', settings.feedback_rate_limit_per_minute)
    shoot, output = await own_image(db, user, shoot_id, output_id, lock=True)
    if output.redo_count != body.expected_redo_count:
        raise AppError('stale_image', 'Refresh this regenerated image before rating.', 409)
    if output.status not in ('ready', 'needs_review') or not output.image_key:
        raise AppError('output_not_ready', 'Only finished images can be rated.', 409)
    allowed = await db.run_sync(lambda session: runtime.context(session, user.workspace_id, lock=True))
    if not allowed:
        raise AppError('learning_unavailable', 'Feedback requires learning consent and the master switch.', 409)
    version = runtime.image_version(output)
    row = await db.scalar(select(FeedbackRating).where(FeedbackRating.output_id == output_id,
        FeedbackRating.workspace_id == user.workspace_id, FeedbackRating.image_version == version))
    stars = body.stars if 'stars' in body.model_fields_set else row.stars if row else None
    preferred = body.preferred if body.preferred is not None else row.preferred if row else False
    if preferred and stars is not None and stars < 3:
        raise AppError('contradictory_rating', 'A preferred image cannot have a negative star rating.', 422)
    if preferred:
        from sqlalchemy import update
        await db.execute(update(FeedbackRating).where(FeedbackRating.workspace_id == user.workspace_id,
            FeedbackRating.shoot_id == shoot_id, FeedbackRating.preferred.is_(True),
            FeedbackRating.output_id != output_id).values(preferred=False))
        await db.flush()
    signals = ['like'] if preferred or stars is not None and stars >= 4 else ['dislike'] if stars is not None and stars <= 2 else []
    saved = await db.run_sync(lambda session: runtime.record(session, shoot, output, signals,
                                                            locked=allowed, user_id=user.user_id))
    if row is None:
        row = FeedbackRating(workspace_id=user.workspace_id, shoot_id=shoot_id, output_id=output_id,
                             image_version=version, stars=stars, preferred=preferred)
        db.add(row)
    elif (row.stars, row.preferred) != (stars, preferred):
        row.stars, row.preferred, row.revision = stars, preferred, row.revision + 1
    await db.flush()
    await db.run_sync(lambda session: capture_output(session, output_id, 'customer_rating',
        event_key=f'rating:{row.id}:{row.revision}', extra={'stars': stars, 'preferred': preferred}))
    return await _committed(db, shoot, output, [saved])


async def _committed(db, shoot, output, rows) -> dict:
    """Commit, start the queued interpretation at once, and answer with the saved state. Nothing is generated or
    charged here: that happens only when the customer regenerates."""
    from app.workers import outbox

    keys = [runtime.interpret_key(r) for r in rows if r.corrections_status == "pending"]
    await db.commit()
    if keys:
        await run_in_threadpool(outbox.nudge, *keys)
    return await db.run_sync(lambda s: saved_state(s, shoot, output))


@router.post("/{shoot_id}/outputs/{output_id}/feedback/restore")
async def restore_feedback(
    shoot_id: uuid.UUID, output_id: uuid.UUID,
    user: CurrentUser = Depends(current_user), db: AsyncSession = Depends(get_db),
):
    """Undo a deletion, within settings.feedback_undo_hours."""
    shoot, output = await own_image(db, user, shoot_id, output_id, lock=True)
    rows = await db.run_sync(lambda s: runtime.restore(s, user.workspace_id, output))
    if not rows:
        raise AppError("nothing_to_restore", "There is no deleted feedback to restore", 409)
    return await _committed(db, shoot, output, rows)


@router.put("/{shoot_id}/outputs/{output_id}/feedback/outcome")
async def answer_outcome(
    shoot_id: uuid.UUID, output_id: uuid.UUID, body: OutcomeIn,
    user: CurrentUser = Depends(current_user), db: AsyncSession = Depends(get_db),
):
    """"Did we fix your issue?" for the version shown now."""
    shoot, output = await own_image(db, user, shoot_id, output_id, lock=True)
    if output.redo_count != body.expected_redo_count:
        raise AppError("stale_image", "This image was regenerated. Refresh it before answering.", 409)
    if not await db.run_sync(lambda s: runtime.context(s, user.workspace_id, lock=True)):
        raise AppError("learning_unavailable", "Feedback is turned off", 409)
    outcome = await db.run_sync(lambda s: current_outcome(s, output))
    if outcome is None:
        raise AppError("no_correction", "This version was not made from feedback", 409)
    outcome.answer, outcome.answered_at = body.answer, datetime.now(UTC)
    return await _committed(db, shoot, output, [])


@router.delete("/{shoot_id}/outputs/{output_id}/feedback")
async def delete_feedback(
    shoot_id: uuid.UUID, output_id: uuid.UUID,
    user: CurrentUser = Depends(current_user), db: AsyncSession = Depends(get_db),
):
    # Retraction remains available while the global switch is off, and suppresses fallback to a weak keep signal.
    _, output = await own_image(db, user, shoot_id, output_id, lock=True)
    from app.db.models import Workspace

    await db.get(Workspace, user.workspace_id, with_for_update=True)
    await db.run_sync(lambda s: runtime.withdraw(s, output))
    await db.run_sync(lambda s: runtime.retire_models(s, user.workspace_id))
    await db.commit()
    return {"available": False, "needs_consent": False, "signals": []}
