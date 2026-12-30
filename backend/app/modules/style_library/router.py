"""The style library over HTTP, in two tiers.

The reference photos are ShowPic's own editorial material. Site admins see and manage every
entry; customers see only its name, gender and a downscaled preview, with no photography data or file name.
That is enforced by returning two different response models, so a field cannot leak by being forgotten in one of
them, and by serving the bytes only from an admin-only endpoint. The files are never copied into apps/web/public
(backend/tests/test_style_library_private.py keeps them out).
"""

import asyncio
import json
import mimetypes
import uuid
from concurrent.futures import ThreadPoolExecutor

from fastapi import APIRouter, Body, Depends, File, Form, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai import style_library
from app.core import storage
from app.core.errors import AppError
from app.core.security import CurrentUser, current_user
from app.db.models import StyleLibraryEntry
from app.db.session import get_db
from app.modules.admin.router import site_admin, validated_image

router = APIRouter(prefix="/v1/style-library", tags=["style-library"])
admin_router = APIRouter(prefix="/v1/admin/style-library", tags=["style-library"])

# The picker requests every preview at once. Two threads of their own bound the memory (full-size decodes) and the
# sync DB connections that burst can take, and leave the event loop and the shared threadpool free for other requests.
_preview_pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="style-preview")


def display_name(entry: dict) -> str:
    """'Red studio' from the id. The id is already public (it is stored in generation_meta.style_reference)."""
    return entry["id"].replace("_", " ").capitalize()


class EntryName(BaseModel):
    """What a signed-in customer may see: which looks exist, who is in them and a small preview - the photograph
    they are choosing - and nothing about how it was shot. The preview is downscaled (PREVIEW_MAX_SIDE) and
    served only to a session; the full-resolution file stays admin-only."""

    id: str
    name: str
    subject_gender: str
    preview_url: str


class EntryFull(EntryName):
    """Site admins only."""

    file: str
    framing: str
    angle: str
    setting: str
    light: str
    tags: list[str]
    photography: dict
    match_strict: bool
    image_url: str
    subject: dict
    retired: bool = False


def preview_url(entry: dict) -> str:
    return f"/v1/style-library/{entry['id']}/preview"


def _name(entry: dict) -> EntryName:
    return EntryName(id=entry["id"], name=display_name(entry),
                     subject_gender=entry["subject_gender"], preview_url=preview_url(entry))  # fmt: skip


def _full(entry: dict) -> EntryFull:
    return EntryFull(
        id=entry["id"],
        name=display_name(entry),
        subject_gender=entry["subject_gender"],
        preview_url=preview_url(entry),
        image_url=f"/v1/admin/style-library/{entry['id']}/image",
        **{k: entry[k] for k in ("file", "framing", "angle", "setting", "light", "tags", "photography",
                                 "match_strict", "subject")},  # fmt: skip
    )


@router.get("", response_model=list[EntryName])
async def list_entries(user: CurrentUser = Depends(current_user)):
    """Website sessions only receive picker metadata; full entries use the admin API."""
    entries = style_library.load_library()
    return [_name(e) for e in entries]


@router.get("/{entry_id}/preview")
async def entry_preview(entry_id: str, user: CurrentUser = Depends(current_user), db: AsyncSession = Depends(get_db)):
    """The downscaled preview, for any signed-in customer. entry_id is matched against the loaded library before
    any file is touched, so a caller cannot reach a path of their own choosing."""
    await db.commit()  # frees the connection the auth check used, so waiting previews cannot starve the pool

    def build() -> bytes | None:
        entry = style_library.get_entry(entry_id)
        return style_library.preview_webp(entry) if entry else None

    content = await asyncio.get_running_loop().run_in_executor(_preview_pool, build)
    if content is None:
        raise AppError("not_found", "Unknown style library entry", 404)
    return Response(
        content=content,
        media_type="image/webp",
        headers={"Cache-Control": "private, no-cache", "X-Robots-Tag": "noindex, noimageindex"},
    )


@admin_router.get("/{entry_id}/image")
async def entry_image(entry_id: str, user: CurrentUser = Depends(site_admin)):
    """The reference photo itself. Site admins only; everyone else gets 403 from the dependency.

    entry_id is matched against the loaded library before any file is touched, so a caller cannot reach a path
    of their own choosing."""
    entry = style_library.get_entry(entry_id)
    if entry is None:
        raise AppError("not_found", "Unknown style library entry", 404)
    data = style_library.original_photo(entry)
    media_type = mimetypes.guess_type(entry["file"])[0] or "application/octet-stream"
    return Response(
        content=data,
        media_type=media_type,
        headers={"Cache-Control": "no-store", "X-Robots-Tag": "noindex, noimageindex"},
    )


@admin_router.get("", response_model=list[EntryFull])
async def admin_list_entries(user: CurrentUser = Depends(site_admin)):
    retired = {r.id: r.retired for r in style_library._rows()}
    return [_full(e).model_copy(update={"retired": retired.get(e["id"], False)})
            for e in style_library.load_library(include_retired=True)]


@admin_router.get("/schema")
async def entry_schema(user: CurrentUser = Depends(site_admin)):
    """UI controls derive from the validator's vocabulary, never a second schema."""
    return {"keys": sorted(style_library.ENTRY_KEYS),
            "choices": {"subject_gender": sorted(style_library.SUBJECT_GENDERS),
                        **{f"photography.{k}": sorted(v) for k, v in style_library.PHOTOGRAPHY_CHOICES.items()}},
            "text": [*style_library.PHOTOGRAPHY_TEXT], "subject": style_library.SUBJECT_KEYS,
            "template": style_library._data()["entries"][0]}


def checked(entry: dict):
    try:
        style_library.validate_entry(entry)
    except style_library.LibraryError as exc:
        raise AppError("validation_error", str(exc), 422,
                       {"errors": [{"loc": ["body", *exc.field.split(".")], "msg": str(exc)}]}) from exc


async def existing_row(entry_id: str, db: AsyncSession) -> StyleLibraryEntry:
    entry = style_library.get_entry(entry_id)
    if entry is None:
        raise AppError("not_found", "Unknown style library entry", 404)
    row = await db.get(StyleLibraryEntry, entry_id)
    if row is None:
        row = StyleLibraryEntry(id=entry_id, metadata_json=entry, retired=False)
        db.add(row)
    return row


async def commit_row(db: AsyncSession):
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise AppError("conflict", "Entry already exists; reload and try again", 409) from exc


@admin_router.post("", response_model=EntryFull, status_code=201)
async def create_entry(metadata: str = Form(...), file: UploadFile = File(...),
                       user: CurrentUser = Depends(site_admin), db: AsyncSession = Depends(get_db)):
    try:
        entry = json.loads(metadata)
    except ValueError as exc:
        raise AppError("validation_error", "metadata must be a JSON object", 422) from exc
    if not isinstance(entry, dict):
        raise AppError("validation_error", "metadata must be a JSON object", 422)
    checked(entry)
    if style_library.get_entry(entry["id"]):
        raise AppError("conflict", "Entry id already exists", 409)
    data = await validated_image(file)
    key = f"style-library/{uuid.uuid4()}.{storage.ALLOWED_TYPES[file.content_type]}"
    storage.put_bytes(key, data, file.content_type)
    entry["file"] = key
    db.add(StyleLibraryEntry(id=entry["id"], metadata_json=entry, photo_key=key, retired=False))
    await commit_row(db)
    return _full(entry)


@admin_router.put("/{entry_id}", response_model=EntryFull)
async def update_entry(entry_id: str, entry: dict = Body(...), user: CurrentUser = Depends(site_admin),
                       db: AsyncSession = Depends(get_db)):
    checked(entry)
    row = await existing_row(entry_id, db)
    if entry["id"] != entry_id or entry["file"] != row.metadata_json["file"]:
        raise AppError("validation_error", "id and file cannot be edited; use replace photo", 422)
    row.metadata_json = entry
    await commit_row(db)
    return _full(entry).model_copy(update={"retired": row.retired})


@admin_router.put("/{entry_id}/image", response_model=EntryFull)
async def replace_photo(entry_id: str, file: UploadFile = File(...), user: CurrentUser = Depends(site_admin),
                        db: AsyncSession = Depends(get_db)):
    row = await existing_row(entry_id, db)
    data = await validated_image(file)
    key = f"style-library/{uuid.uuid4()}.{storage.ALLOWED_TYPES[file.content_type]}"
    storage.put_bytes(key, data, file.content_type)
    row.photo_key = key
    row.metadata_json = {**row.metadata_json, "file": key}
    await commit_row(db)
    return _full(row.metadata_json).model_copy(update={"retired": row.retired})


@admin_router.delete("/{entry_id}")
async def retire_entry(entry_id: str, user: CurrentUser = Depends(site_admin), db: AsyncSession = Depends(get_db)):
    row = await existing_row(entry_id, db)
    row.retired = True
    await commit_row(db)
    return {"ok": True}
