"""The style library over HTTP, in two tiers.

The reference photos are ShowPic's own editorial material. Site admins (SITE_ADMIN_USER_IDS) see and manage every
entry; everyone else sees a name and nothing else - no photo, no photography data, no pose text, no file name.
That is enforced by returning two different response models, so a field cannot leak by being forgotten in one of
them, and by serving the bytes only from an admin-only endpoint. The files are never copied into apps/web/public
(backend/tests/test_style_library_private.py keeps them out).
"""

import mimetypes

from fastapi import APIRouter, Depends
from fastapi.responses import Response
from pydantic import BaseModel

from app.ai import style_library
from app.core.errors import AppError
from app.core.security import CurrentUser, current_user
from app.modules.admin.router import _is_site_admin, site_admin

router = APIRouter(prefix="/v1/style-library", tags=["style-library"])
admin_router = APIRouter(prefix="/v1/admin/style-library", tags=["style-library"])


def display_name(entry: dict) -> str:
    """'Red studio' from the id. The id is already public (it is stored in generation_meta.style_reference)."""
    return entry["id"].replace("_", " ").capitalize()


class EntryName(BaseModel):
    """What a signed-in customer may see: which looks exist, who is in them and a small preview - nothing about
    how they are shot. The customer is choosing the photograph their garment will be put into, so they have to be
    able to see it; the preview is downscaled (style_library.PREVIEW_MAX_SIDE) and served only to a session."""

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


def preview_url(entry: dict) -> str:
    return f"/v1/style-library/{entry['id']}/preview"


def _name(entry: dict) -> EntryName:
    return EntryName(
        id=entry["id"],
        name=display_name(entry),
        subject_gender=entry["subject_gender"],
        preview_url=preview_url(entry),
    )


def _full(entry: dict) -> EntryFull:
    return EntryFull(
        id=entry["id"],
        name=display_name(entry),
        subject_gender=entry["subject_gender"],
        preview_url=preview_url(entry),
        image_url=f"/v1/admin/style-library/{entry['id']}/image",
        **{k: entry[k] for k in ("file", "framing", "angle", "setting", "light", "tags", "photography",
                                 "match_strict")},  # fmt: skip
    )


@router.get("", response_model=list[EntryName] | list[EntryFull])
async def list_entries(user: CurrentUser = Depends(current_user)):
    """Names only, unless the caller is a site admin."""
    entries = style_library.load_library()
    if _is_site_admin(user):
        return [_full(e) for e in entries]
    return [_name(e) for e in entries]


@router.get("/{entry_id}/preview")
async def entry_preview(entry_id: str, user: CurrentUser = Depends(current_user)):
    """The downscaled preview, for any signed-in customer. The full-resolution file stays admin-only.

    entry_id is matched against the loaded library before any file is touched."""
    entry = style_library.get_entry(entry_id)
    if entry is None:
        raise AppError("not_found", "Unknown style library entry", 404)
    return Response(
        content=style_library.preview_webp(entry),
        media_type="image/webp",
        headers={"Cache-Control": "private, max-age=3600", "X-Robots-Tag": "noindex, noimageindex"},
    )


@admin_router.get("/{entry_id}/image")
async def entry_image(entry_id: str, user: CurrentUser = Depends(site_admin)):
    """The reference photo itself. Site admins only; everyone else gets 403 from the dependency.

    entry_id is matched against the loaded library before any file is touched, so a caller cannot reach a path
    of their own choosing."""
    entry = style_library.get_entry(entry_id)
    if entry is None:
        raise AppError("not_found", "Unknown style library entry", 404)
    data = (style_library.IMAGES_DIR / entry["file"]).read_bytes()
    media_type = mimetypes.guess_type(entry["file"])[0] or "application/octet-stream"
    return Response(
        content=data,
        media_type=media_type,
        headers={"Cache-Control": "private, max-age=300", "X-Robots-Tag": "noindex, noimageindex"},
    )


@admin_router.get("", response_model=list[EntryFull])
async def admin_list_entries(user: CurrentUser = Depends(site_admin)):
    return [_full(e) for e in style_library.load_library()]
