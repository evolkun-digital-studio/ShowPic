"""Protected renditions of an output (see app.ai.protection): built right after generation + QA, by the
maintenance.build_previews backfill, and on keep for an old output that has no display copy yet."""

import io
import logging
import uuid

from PIL import Image
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.ai import protection
from app.core import storage
from app.core.config import settings
from app.db.models import Member, Output, Workspace
from app.db.session import sync_session

log = logging.getLogger("previews")
NO_OWNER = uuid.UUID(int=0)


def workspace_identity(db: Session, workspace_id) -> tuple[str, uuid.UUID]:
    """(name, owner user id). The owner is the earliest member with role owner (then any member)."""
    name = db.scalar(select(Workspace.name).where(Workspace.id == workspace_id)) or "ShowPic"
    owner = db.scalar(
        select(Member.user_id)
        .where(Member.workspace_id == workspace_id)
        .order_by((Member.role != "owner"), Member.created_at)
        .limit(1)
    )
    return name, owner or NO_OWNER


def build(
    raw: bytes, *, workspace_id, shoot_id, position: int, output_id: uuid.UUID, name: str, owner: uuid.UUID
) -> dict:
    """Render + store the preview and the display copy. Returns the column values and the generation_meta entry."""
    preview = protection.render_preview(raw, mark=protection.payload(output_id, owner))
    display, content_type, ext = protection.render_display(raw)
    preview_key = storage.preview_key(workspace_id, shoot_id, position)
    display_key = storage.display_key(workspace_id, shoot_id, position, ext)
    storage.put_bytes(preview_key, preview, "image/jpeg")
    storage.put_bytes(display_key, display, content_type)
    with Image.open(io.BytesIO(preview)) as img:
        size = list(img.size)
    meta = {
        "version": protection.PREVIEW_VERSION,
        "owner": str(owner),
        "size": size,  # trace-image resizes a capture to this exact size (the bit layout depends on it)
        "watermark": settings.preview_watermark,
        "forensic": settings.forensic_watermark and size[0] * size[1] >= protection.MIN_PIXELS,
    }
    return {"preview_key": preview_key, "display_key": display_key, "meta": meta}


def outdated(out: Output) -> bool:
    """Missing renditions, or a preview built by an older PREVIEW_VERSION."""
    meta = (out.generation_meta or {}).get("preview") or {}
    return not out.preview_key or not out.display_key or meta.get("version", 1) < protection.PREVIEW_VERSION


def ensure(output_id: uuid.UUID, *, force: bool = False) -> bool:
    """(Re)build the renditions of one finished output if missing or outdated. False when there is nothing to do."""
    with sync_session() as db:
        out = db.get(Output, output_id)
        if out is None or not out.image_key or not (force or outdated(out)):
            return False
        image_key, ws, sid, pos = out.image_key, out.workspace_id, out.shoot_id, out.position
        name, owner = workspace_identity(db, ws)
    made = build(
        storage.get_bytes(image_key), workspace_id=ws, shoot_id=sid, position=pos, output_id=output_id,
        name=name, owner=owner,
    )  # fmt: skip
    with sync_session() as db:
        out = db.get(Output, output_id, with_for_update=True)
        if out is None or out.image_key != image_key:  # regenerated meanwhile: its own renditions are newer
            return False
        db.execute(
            update(Output)
            .where(Output.id == output_id)
            .values(
                preview_key=made["preview_key"],
                display_key=made["display_key"],
                generation_meta={**(out.generation_meta or {}), "preview": made["meta"]},
            )
            .execution_options(synchronize_session=False)
        )
    return True
