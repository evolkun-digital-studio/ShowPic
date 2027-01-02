"""Cost and quality metrics: the numbers the design doc says to measure from week 1."""

import io
import re
import uuid

from fastapi import APIRouter, Depends, File, UploadFile
from fastapi.responses import Response
from PIL import Image, UnidentifiedImageError
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from app.core import storage
from app.core.config import settings
from app.core.errors import AppError
from app.core.redis import rate_limit
from app.core.security import CurrentAdmin, CurrentUser, permit, require_role
from app.db.models import Output, Shoot, Workspace
from app.db.session import get_db
from app.security.records import audit

router = APIRouter(prefix="/v1/admin", tags=["admin"])
workspace_router = APIRouter(prefix="/v1/workspace", tags=["workspace"])
public_router = APIRouter(prefix="/v1/homepage", tags=["homepage"])
HERO_SLOTS = {"apparel", "model", "result"}
# CMS image slots for the studio screens. Slot names are defined by the front end (src/config/site-images.ts);
# the API only checks their shape, so new slots need no back-end change.
SLOT_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
SITE_PREFIX = "site/images/"


def site_key(slot: str) -> str:
    if not SLOT_RE.match(slot):
        raise AppError("not_found", "Unknown image slot", 404)
    return f"{SITE_PREFIX}{slot}"


async def validated_image(file: UploadFile) -> bytes:
    if file.content_type not in storage.ALLOWED_TYPES:
        raise AppError("unsupported_type", "Use a JPEG, PNG or WebP image", 415)
    data = await file.read(settings.max_upload_bytes + 1)
    if not data or len(data) > settings.max_upload_bytes:
        raise AppError("invalid_file", "Image is empty or exceeds the upload limit", 400)
    try:
        with Image.open(io.BytesIO(data)) as image:
            if image.format not in {"JPEG", "PNG", "WEBP"} or Image.MIME.get(image.format) != file.content_type:
                raise ValueError("Image type mismatch")
            image.verify()
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError) as exc:
        raise AppError("invalid_file", "Please upload a valid image", 400) from exc
    return data


def hero_key(slot: str) -> str:
    if slot not in HERO_SLOTS:
        raise AppError("not_found", "Unknown image slot", 404)
    return f"site/homepage/hero/{slot}"


def _is_site_admin(user: CurrentUser) -> bool:
    allowed = {value.strip().lower() for value in settings.site_admin_user_ids.split(",") if value.strip()}
    return str(user.user_id).lower() in allowed


@public_router.get("/hero/{slot}")
async def hero_image(slot: str):
    key = hero_key(slot)
    obj = storage.head(key)
    if not obj:
        raise AppError("not_found", "Image not configured", 404)
    return Response(storage.get_bytes(key), media_type=obj.get("ContentType", "image/webp"), headers={"Cache-Control": "no-store"})


@router.get("/homepage/hero")
async def hero_admin(user: CurrentAdmin = Depends(permit("homepage.view"))):
    return {slot: bool(storage.head(hero_key(slot))) for slot in HERO_SLOTS}


@router.put("/homepage/hero/{slot}")
async def upload_hero(slot: str, file: UploadFile = File(...), user: CurrentAdmin = Depends(permit("homepage.edit")),
                      db: AsyncSession = Depends(get_db)):
    key = hero_key(slot)
    storage.put_bytes(key, await validated_image(file), file.content_type)
    audit(db, "homepage_image_changed", "homepage_image", slot, actor_id=user.user_id)
    await db.commit()
    return {"ok": True}


@public_router.get("/images")
async def site_images():
    """Slots that have an uploaded image, with a version for cache-busting: {slot: version}."""
    return {key[len(SITE_PREFIX):]: int(ts) for key, ts in storage.list_keys(SITE_PREFIX)}


@public_router.get("/images/{slot}")
async def site_image(slot: str):
    key = site_key(slot)
    obj = storage.head(key)
    if not obj:
        raise AppError("not_found", "Image not configured", 404)
    # URLs carry ?v=<version>, so a new upload gets a new URL and the old one can be cached.
    return Response(storage.get_bytes(key), media_type=obj.get("ContentType", "image/webp"), headers={"Cache-Control": "public, max-age=86400"})


@router.put("/homepage/images/{slot}")
async def upload_site_image(slot: str, file: UploadFile = File(...), user: CurrentAdmin = Depends(permit("homepage.edit")),
                            db: AsyncSession = Depends(get_db)):
    key = site_key(slot)
    storage.put_bytes(key, await validated_image(file), file.content_type)
    audit(db, "homepage_image_changed", "homepage_image", slot, actor_id=user.user_id)
    await db.commit()
    return {"ok": True}


@router.delete("/homepage/images/{slot}")
async def reset_site_image(slot: str, user: CurrentAdmin = Depends(permit("homepage.edit")), db: AsyncSession = Depends(get_db)):
    """Remove the uploaded image so the slot falls back to the bundled example."""
    storage.delete_key(site_key(slot))
    audit(db, "homepage_image_reset", "homepage_image", slot, actor_id=user.user_id)
    await db.commit()
    return {"ok": True}


@workspace_router.get("/metrics")
async def metrics(user: CurrentUser = Depends(require_role("owner", "admin")), db: AsyncSession = Depends(get_db)):
    row = (
        await db.execute(
            text("""
        SELECT
          (SELECT COALESCE(SUM(cost_usd), 0) FROM provider_calls pc
             JOIN shoots s ON s.id = pc.shoot_id WHERE s.workspace_id = :ws)                     AS ai_cost_usd,
          (SELECT COUNT(*) FROM outputs WHERE workspace_id = :ws AND status IN ('ready','needs_review')) AS generated,
          (SELECT COUNT(*) FROM outputs WHERE workspace_id = :ws AND kept_at IS NOT NULL)          AS kept,
          (SELECT COALESCE(SUM(redo_count), 0) FROM outputs WHERE workspace_id = :ws)              AS redos,
          (SELECT AVG(qa_score) FROM outputs WHERE workspace_id = :ws AND qa_score IS NOT NULL)    AS avg_qa
    """),
            {"ws": user.workspace_id},
        )
    ).one()
    reasons = (
        await db.execute(
            text("""
        SELECT r->>'reason' AS reason, COUNT(*) AS n
        FROM outputs, jsonb_array_elements(redo_reasons) r
        WHERE workspace_id = :ws GROUP BY 1 ORDER BY 2 DESC
    """),
            {"ws": user.workspace_id},
        )
    ).all()
    kept = row.kept or 0
    return {
        "ai_cost_usd": float(row.ai_cost_usd),
        "images_generated": row.generated,
        "images_kept": kept,
        "keep_rate": round(kept / row.generated, 3) if row.generated else None,
        "cost_per_kept_image_usd": round(float(row.ai_cost_usd) / kept, 4) if kept else None,
        "redos": int(row.redos),
        "redo_reasons": {r.reason: r.n for r in reasons},
        "avg_qa_score": round(float(row.avg_qa), 3) if row.avg_qa is not None else None,
    }


# ---------------------------------------------------------------- leak tracing
@workspace_router.post("/trace-image")
async def trace_image(
    file: UploadFile = File(...),
    user: CurrentUser = Depends(require_role("owner", "admin")),
    db: AsyncSession = Depends(get_db),
):
    """Which preview did this image (e.g. a leaked screenshot) come from? Decodes the invisible forensic watermark of
    protected previews (app.ai.protection) and matches it against known outputs.

    Scope: a workspace owner/admin searches their own workspace; legacy allowlisted users search all.
    Crop the capture to the image itself before uploading. Heavy cropping, rotation, strong resizing, filters or
    heavy recompression can destroy the mark, so "not found" never proves an image did not come from ShowPic."""
    from app.ai import protection

    data = await validated_image(file)
    await rate_limit(f"trace:{user.workspace_id}", 20)
    q = (
        select(
            Output.id,
            Output.shoot_id,
            Output.workspace_id,
            Output.created_at,
            Output.kept_at,
            Output.generation_meta["preview"].label("preview"),
        )
        .where(Output.preview_key.is_not(None))
        .order_by(Output.created_at.desc())
    )
    if not _is_site_admin(user):
        q = q.where(Output.workspace_id == user.workspace_id)
    rows = (await db.execute(q)).all()

    def search():
        groups: dict[tuple[int, int], tuple[list, list]] = {}
        for row in rows:
            meta = row.preview or {}
            if not meta.get("forensic") or not meta.get("size"):
                continue
            payloads, members = groups.setdefault(tuple(meta["size"]), ([], []))
            payloads.append(protection.payload(row.id, uuid.UUID(meta.get("owner") or str(uuid.UUID(int=0)))))
            members.append(row)
        matrices = {size: (protection.candidate_signs(p), m) for size, (p, m) in groups.items()}
        return protection.trace(protection.load_upload(data), matrices)

    found = await run_in_threadpool(search)
    if found is None:
        return {
            "found": False,
            "detail": "not found",
            "searched": len(rows),
            "note": "No forensic watermark matched. Crop the capture to the image and try again; heavy cropping, "
            "resizing or compression can destroy the mark.",
        }
    row, z = found
    ws = await db.get(Workspace, row.workspace_id)
    shoot = await db.get(Shoot, row.shoot_id)
    return {
        "found": True,
        "output_id": row.id,
        "workspace": {"id": row.workspace_id, "name": ws.name if ws else None},
        "shoot": {"id": row.shoot_id, "tool": shoot.tool if shoot else None,
                  "preset": (shoot.preset_snapshot or {}).get("name") if shoot else None},
        "created_at": row.created_at,
        "kept": row.kept_at is not None,
        "viewer_user_id": (row.preview or {}).get("owner"),  # the workspace owner embedded in the mark
        "confidence_z": round(z, 1),  # output-id half: a random id scores ~N(0, 1); a match needs >= 6
    }
