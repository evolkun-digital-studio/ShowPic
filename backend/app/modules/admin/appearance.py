"""Appearance -> Authentication page: the photo beside the login and sign-up forms, and the words above them.

One row holds the published page and an optional draft. Tablet and mobile can override the desktop picture.
Uploads and saves only touch the draft; visitors see the changes after publication.
"""

import logging
import uuid
from datetime import UTC, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, File, Form, Query, UploadFile
from fastapi.responses import Response
from PIL import Image
from pydantic import BaseModel, ConfigDict, Field, Json, StringConstraints
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from app.core import mailer, storage
from app.core.errors import AppError, not_found
from app.core.security import CurrentAdmin, permit
from app.db.models import AuditLog, AuthPageSettings
from app.db.session import get_db
from app.modules.admin.pictures import BUILT_IN, Picture, prepare
from app.modules.admin.router import validated_image
from app.modules.auth import google

admin = APIRouter(prefix="/v1/admin/appearance/auth-page", tags=["admin-appearance"])
public = APIRouter(prefix="/v1/auth/page", tags=["auth"])
log = logging.getLogger(__name__)


def _line(longest: int, shortest: int = 0):
    return Annotated[str, StringConstraints(strip_whitespace=True, min_length=shortest, max_length=longest)]


class Words(BaseModel):
    """Above the login and sign-up forms. An empty highlight or description is left out of the page.

    Keep the defaults and limits in step with DEFAULT_TEXT and TEXT_LIMITS in apps/web/src/lib/auth-page.ts
    """

    model_config = ConfigDict(extra="forbid")
    heading: _line(60, 1) = "Your Clothes."
    highlight: _line(60) = "Endless Possibilities."
    description: _line(200) = "Create stunning fashion visuals without the traditional photoshoot."


class Pictures(Picture):
    tablet: Picture | None = None
    mobile: Picture | None = None
    text: Words = Field(default_factory=Words)  # rows saved before the words could be edited have none


Device = Literal["desktop", "tablet", "mobile"]


class PictureIn(Pictures):
    expected_revision: int = Field(ge=1)

    def picture(self) -> dict:
        return self.model_dump(exclude={"expected_revision"})


class StateOut(BaseModel):
    revision: int
    published: Pictures
    draft: Pictures | None
    updated_at: datetime | None
    published_at: datetime | None


class PageOut(BaseModel):
    picture: Picture
    tablet: Picture | None = None
    mobile: Picture | None = None
    text: Words
    google: bool
    password_reset: bool


# Keep in step with DEFAULT_PICTURE in apps/web/src/lib/auth-page.ts
DEFAULT = {"image": "default", "focus_x": 50.0, "focus_y": 30.0, "zoom": 1.0}


def _key(image_id) -> str:
    return f"site/auth-page/{image_id}.webp"


def _image_ids(pictures: dict | None) -> set[str]:
    if not pictures:
        return set()
    return {p["image"] for p in (pictures, pictures.get("tablet"), pictures.get("mobile"))
            if p and p["image"] not in BUILT_IN}


def _uploads(row: AuthPageSettings) -> set[str]:
    return _image_ids(row.published) | _image_ids(row.draft)


def _state(row: AuthPageSettings) -> StateOut:
    return StateOut(revision=row.revision, published=row.published or DEFAULT, draft=row.draft,
                    updated_at=row.updated_at, published_at=row.published_at)


def _unavailable() -> AppError:
    return AppError("appearance_unavailable", "Apply the latest database migration to manage this page.", 503)


async def _row(db: AsyncSession, expected_revision: int | None = None) -> AuthPageSettings:
    query = select(AuthPageSettings).where(AuthPageSettings.id == 1)
    try:
        row = await db.scalar(query if expected_revision is None else query.with_for_update())
    except SQLAlchemyError as exc:
        await db.rollback()
        raise _unavailable() from exc
    if row is None:
        raise _unavailable()
    if expected_revision is not None and row.revision != expected_revision:
        raise AppError("stale_revision", "Someone else changed this page. Reload to see their version.", 409)
    return row


async def _save(db: AsyncSession, row: AuthPageSettings, before: set[str]) -> StateOut:
    row.revision += 1
    row.updated_at = datetime.now(UTC)
    state = _state(row)
    unused = before - _uploads(row)
    await db.commit()
    for image_id in unused:  # after the commit: a failed save must not lose the picture it still points at
        try:
            await run_in_threadpool(storage.delete_key, _key(image_id))
        except Exception:  # an orphaned file is harmless
            log.warning("unused authentication page image was not deleted: %s", image_id)
    return state


def _check_images(row: AuthPageSettings, pictures: dict) -> None:
    if _image_ids(pictures) - _uploads(row):
        raise AppError("unknown_image", "Upload the image again", 422)


@admin.get("", response_model=StateOut)
async def get_state(_: CurrentAdmin = Depends(permit("auth_page.view")), db: AsyncSession = Depends(get_db)):
    return _state(await _row(db))


@admin.post("/image", response_model=StateOut, status_code=201)
async def upload_image(file: UploadFile = File(...), expected_revision: int = Query(ge=1),
                       device: Device = Query(default="desktop"),
                       pictures: Json[Pictures] | None = Form(default=None),
                       _: CurrentAdmin = Depends(permit("auth_page.edit")), db: AsyncSession = Depends(get_db)):
    """Store a new draft picture for the selected device, centred and uncropped."""
    data = await validated_image(file)
    try:
        data = await run_in_threadpool(prepare, data)
    except (OSError, ValueError, Image.DecompressionBombError) as exc:
        raise AppError("invalid_file", "Please upload a valid image", 400) from exc
    image_id = str(uuid.uuid4())
    await run_in_threadpool(storage.put_bytes, _key(image_id), data, "image/webp")
    try:
        row = await _row(db, expected_revision)
        before = _uploads(row)
        draft = pictures.model_dump() if pictures else dict(row.draft or row.published or DEFAULT)
        _check_images(row, draft)
        picture = {"image": image_id, "focus_x": 50.0, "focus_y": 50.0, "zoom": 1.0}
        if device == "desktop":
            draft.update(picture)
        else:
            draft[device] = picture
        row.draft = draft
        return await _save(db, row, before)
    except Exception:
        await db.rollback()
        await run_in_threadpool(storage.delete_key, _key(image_id))
        raise


@admin.get("/image/{image_id}")
async def draft_image(image_id: uuid.UUID, _: CurrentAdmin = Depends(permit("auth_page.view")), db: AsyncSession = Depends(get_db)):
    if str(image_id) not in _uploads(await _row(db)):
        raise not_found("Image")
    return Response(await run_in_threadpool(storage.get_bytes, _key(image_id)), media_type="image/webp",
                    headers={"Cache-Control": "private, no-store"})


@admin.put("/draft", response_model=StateOut)
async def save_draft(body: PictureIn, _: CurrentAdmin = Depends(permit("auth_page.edit")), db: AsyncSession = Depends(get_db)):
    row = await _row(db, body.expected_revision)
    pictures = body.picture()
    _check_images(row, pictures)
    before = _uploads(row)
    row.draft = pictures
    return await _save(db, row, before)


@admin.delete("/draft", response_model=StateOut)
async def discard_draft(expected_revision: int = Query(ge=1), _: CurrentAdmin = Depends(permit("auth_page.edit")),
                        db: AsyncSession = Depends(get_db)):
    row = await _row(db, expected_revision)
    before = _uploads(row)
    row.draft = None
    return await _save(db, row, before)


@admin.post("/publish", response_model=StateOut)
async def publish(body: PictureIn, user: CurrentAdmin = Depends(permit("auth_page.publish")), db: AsyncSession = Depends(get_db)):
    row = await _row(db, body.expected_revision)
    pictures = body.picture()
    _check_images(row, pictures)
    before, previous = _uploads(row), row.published or DEFAULT
    row.published, row.draft, row.published_at = pictures, None, datetime.now(UTC)
    db.add(AuditLog(actor_id=user.user_id, action="auth_page_published", entity="auth_page_settings", entity_id="1",
                    before=previous, after=row.published))
    return await _save(db, row, before)


# ---------------------------------------------------------------- what the login and sign-up pages read
async def _published(db: AsyncSession) -> dict:
    """Signing in must never depend on this picture: without the table or the row, the default is shown."""
    try:
        return await db.scalar(select(AuthPageSettings.published).where(AuthPageSettings.id == 1)) or DEFAULT
    except SQLAlchemyError:
        await db.rollback()
        log.warning("authentication page settings could not be read; showing the default image")
        return DEFAULT


@public.get("", response_model=PageOut)
async def page(db: AsyncSession = Depends(get_db)):
    pictures = Pictures.model_validate(await _published(db))
    desktop = Picture(**pictures.model_dump(exclude={"tablet", "mobile", "text"}))
    return PageOut(picture=desktop, tablet=pictures.tablet, mobile=pictures.mobile, text=pictures.text,
                   google=google.configured(), password_reset=mailer.configured())


@public.get("/image/{image_id}")
async def published_image(image_id: uuid.UUID, db: AsyncSession = Depends(get_db)):
    if str(image_id) not in _image_ids(await _published(db)):  # drafts stay private
        raise not_found("Image")
    # Every upload has its own id, so a cached copy can never be out of date
    return Response(await run_in_threadpool(storage.get_bytes, _key(image_id)), media_type="image/webp",
                    headers={"Cache-Control": "public, max-age=31536000, immutable"})
