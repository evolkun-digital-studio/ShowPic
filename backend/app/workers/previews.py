"""Protected renditions of an output (see app.ai.protection).

First-preview critical path: only the watermarked preview is built right after generation + QA. The clean display
copy is built after KEEP by exports.build_display (the browser keeps showing the preview until it exists), by the
maintenance.build_previews backfill, and on demand by ensure()."""

import io
import logging
import time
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


def build_preview(
    raw: bytes,
    *,
    workspace_id,
    shoot_id,
    position: int,
    output_id: uuid.UUID,
    name: str,
    owner: uuid.UUID,
    timings: dict | None = None,
) -> dict:
    """Render and store only the protected preview required for first visibility."""
    started = time.perf_counter()
    preview = protection.render_preview(raw, mark=protection.payload(output_id, owner))
    encoded = time.perf_counter()
    preview_key = storage.preview_key(workspace_id, shoot_id, position)
    storage.put_bytes(preview_key, preview, "image/jpeg")
    if timings is not None:
        timings["image_encode_ms"] = timings.get("image_encode_ms", 0) + int((encoded - started) * 1000)
        timings["storage_write_ms"] = timings.get("storage_write_ms", 0) + int((time.perf_counter() - encoded) * 1000)
    with Image.open(io.BytesIO(preview)) as img:
        size = list(img.size)
    meta = {
        "version": protection.PREVIEW_VERSION,
        "owner": str(owner),
        "size": size,  # trace-image resizes a capture to this exact size (the bit layout depends on it)
        "watermark": settings.preview_watermark,
        "forensic": settings.forensic_watermark and size[0] * size[1] >= protection.MIN_PIXELS,
    }
    return {"preview_key": preview_key, "meta": meta}


def build_display(raw: bytes, *, workspace_id, shoot_id, position: int) -> str:
    display, content_type, ext = protection.render_display(raw)
    key = storage.display_key(workspace_id, shoot_id, position, ext)
    storage.put_bytes(key, display, content_type)
    return key


def build(
    raw: bytes, *, workspace_id, shoot_id, position: int, output_id: uuid.UUID, name: str, owner: uuid.UUID
) -> dict:
    """Compatibility helper used by maintenance: build both renditions."""
    shown = build_preview(
        raw,
        workspace_id=workspace_id,
        shoot_id=shoot_id,
        position=position,
        output_id=output_id,
        name=name,
        owner=owner,
    )
    shown["display_key"] = build_display(
        raw, workspace_id=workspace_id, shoot_id=shoot_id, position=position
    )
    return shown


def outdated(out: Output) -> bool:
    """Missing renditions, or a preview built by an older PREVIEW_VERSION."""
    meta = (out.generation_meta or {}).get("preview") or {}
    return (
        not out.preview_key
        or (out.kept_at is not None and not out.display_key)
        or meta.get("version", 1) < protection.PREVIEW_VERSION
    )


def ensure(output_id: uuid.UUID, *, force: bool = False) -> bool:
    """(Re)build the renditions of one finished output if missing or outdated. False when there is nothing to do."""
    with sync_session() as db:
        out = db.get(Output, output_id)
        if out is None or not out.image_key or not (force or outdated(out)):
            return False
        image_key, ws, sid, pos = out.image_key, out.workspace_id, out.shoot_id, out.position
        name, owner = workspace_identity(db, ws)
    raw = storage.get_bytes(image_key)
    made = {}
    with sync_session() as db:
        current = db.get(Output, output_id)
        need_preview = force or not current.preview_key or (
            (current.generation_meta or {}).get("preview", {}).get("version", 1) < protection.PREVIEW_VERSION
        )
        need_display = current.kept_at is not None and (force or not current.display_key)
    if need_preview:
        made.update(build_preview(
            raw, workspace_id=ws, shoot_id=sid, position=pos, output_id=output_id,
            name=name, owner=owner,
        ))  # fmt: skip
    if need_display:
        made["display_key"] = build_display(raw, workspace_id=ws, shoot_id=sid, position=pos)
    with sync_session() as db:
        out = db.get(Output, output_id, with_for_update=True)
        if out is None or out.image_key != image_key:  # regenerated meanwhile: its own renditions are newer
            return False
        db.execute(
            update(Output)
            .where(Output.id == output_id)
            .values(
                preview_key=made.get("preview_key", out.preview_key),
                display_key=made.get("display_key", out.display_key),
                generation_meta={
                    **(out.generation_meta or {}),
                    **({"preview": made["meta"]} if "meta" in made else {}),
                },
            )
            .execution_options(synchronize_session=False)
        )
    return True
