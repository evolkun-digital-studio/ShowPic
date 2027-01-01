"""Model identities in the database: uploads, drafts, review, approval, and what a shoot may use.

A model has at most one approved version (asset_version) and one draft (draft_version). Everything an administrator
changes goes into the draft; the approved version stays in use until the draft is approved, and older versions stay for
the shoots that used them. Sheets, crops and heads are private; customers only ever get the approved thumbnail and name.

The new shoots columns are not part of the Shoot class: Option 1 never reads or writes them.
"""

import hashlib
import io
import logging
import uuid
from datetime import UTC, datetime, timedelta

import cv2
import numpy as np
from PIL import Image
from sqlalchemy import func, select, text, update
from sqlalchemy.orm import Session

from app.ai import colour
from app.core import storage
from app.core.errors import AppError
from app.db.models import ModelIdentity, ModelIdentityAsset
from app.db.session import sync_session
from app.identity import PIPELINE_VERSION, faces, sheet

log = logging.getLogger("identity.store")
JOB = "identities.process"
SHEET = "sheet"
STUCK_AFTER = timedelta(minutes=10)
DIFFERENT_PERSON = 0.20  # two photos of one model below this (faces >= COMPARE_PX wide) are flagged for the reviewer
COMPARE_PX = 64
MAX_ORIGINALS = 20
IDENTITY_ROLES = ("face_closeup", "front", "three_quarter", "left_profile", "right_profile")


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _png(rgb: np.ndarray | Image.Image) -> bytes:
    im = rgb if isinstance(rgb, Image.Image) else Image.fromarray(rgb)
    buf = io.BytesIO()
    im.save(buf, format="PNG", icc_profile=colour.srgb_icc())
    return buf.getvalue()


def _key(model_id, version: int, ext: str) -> str:
    return f"{storage.MODEL_IDENTITY_PREFIX}{model_id}/v{version}/{uuid.uuid4()}.{ext}"


# ---------------------------------------------------------------- what customers may choose
def _available():
    return (
        ModelIdentity.status == "ready",
        ModelIdentity.is_active,
        ModelIdentity.authorization_status == "authorized",
        ModelIdentity.archived_at.is_(None),
        ModelIdentity.asset_version > 0,
    )


def available(db: Session, collection: str | None = None) -> list[ModelIdentity]:
    q = select(ModelIdentity).where(*_available())
    if collection:
        q = q.where(ModelIdentity.collection == collection)
    return list(db.scalars(q.order_by(ModelIdentity.sort_order, ModelIdentity.created_at)))


def available_one(db: Session, model_id: uuid.UUID) -> ModelIdentity | None:
    return db.scalar(select(ModelIdentity).where(ModelIdentity.id == model_id, *_available()))


def thumbnail(db: Session, model: ModelIdentity) -> ModelIdentityAsset | None:
    return db.scalar(select(ModelIdentityAsset).where(
        ModelIdentityAsset.model_id == model.id, ModelIdentityAsset.version == model.asset_version,
        ModelIdentityAsset.asset_type == "thumbnail"))  # fmt: skip


def heads(db: Session, model_id: uuid.UUID, version: int) -> list[ModelIdentityAsset]:
    """The approved identity images of one version, the main portrait (flag "main") first."""
    rows = [a for a in assets(db, model_id, version) if a.asset_type == "head"]
    return sorted(rows, key=lambda a: "main" not in a.flags)


# ---------------------------------------------------------------- which identity a shoot uses
def bind_shoot(db: Session, shoot_id: uuid.UUID, *, model: ModelIdentity, reference_id: str) -> None:
    """Inside the transaction that creates the shoot. The version is pinned: later photo changes do not affect it."""
    db.execute(
        text(
            "UPDATE shoots SET generation_mode = 'MODEL_IDENTITY_REFERENCE', selected_model_id = :model, "
            "selected_model_version = :version, reference_image_id = :ref, identity_pipeline_version = :pipeline, "
            "identity_validation_status = 'pending' WHERE id = :id"
        ),
        {"id": shoot_id, "model": model.id, "version": model.asset_version, "ref": reference_id,
         "pipeline": PIPELINE_VERSION},
    )  # fmt: skip


def selection(db: Session, shoot_id: uuid.UUID):
    """The stored selection of an Option 2 shoot with the model's name and current authorisation, or None."""
    return db.execute(
        text(
            "SELECT s.selected_model_id AS model_id, s.selected_model_version AS version, s.reference_image_id, "
            "s.identity_validation_status AS validation, m.name, m.authorization_status FROM shoots s "
            "JOIN model_identities m ON m.id = s.selected_model_id "
            "WHERE s.id = :id AND s.generation_mode = 'MODEL_IDENTITY_REFERENCE'"
        ),
        {"id": shoot_id},
    ).first()


def update_validation(db: Session, shoot_id: uuid.UUID) -> None:
    """The shoot's status is its weakest image's: one unverified face keeps the shoot unverified."""
    db.execute(
        text(
            """
        UPDATE shoots SET identity_validation_status = COALESCE((
            SELECT CASE WHEN bool_or(v = 'FAIL') THEN 'failed' WHEN bool_or(v = 'UNKNOWN') THEN 'unverified'
                        WHEN bool_or(v = 'PASS') THEN 'verified' WHEN bool_or(v = 'NOT_APPLICABLE') THEN 'not_applicable' END
            FROM (SELECT c ->> 'verdict' AS v FROM outputs o,
                  jsonb_array_elements(COALESCE(o.qa_details -> 'quality_report' -> 'checks', '[]'::jsonb)) c
                  WHERE o.shoot_id = :id AND c ->> 'name' = 'identity_match') t), identity_validation_status)
        WHERE id = :id"""
        ),
        {"id": shoot_id},
    )


# ---------------------------------------------------------------- drafts
def get(db: Session, model_id: uuid.UUID, *, lock: bool = False) -> ModelIdentity:
    q = select(ModelIdentity).where(ModelIdentity.id == model_id).execution_options(populate_existing=True)
    model = db.scalar(q.with_for_update() if lock else q)
    if model is None:
        raise AppError("not_found", "Model not found", 404)
    return model


def assets(db: Session, model_id: uuid.UUID, version: int | None) -> list[ModelIdentityAsset]:
    return list(db.scalars(select(ModelIdentityAsset).where(
        ModelIdentityAsset.model_id == model_id, ModelIdentityAsset.version == version,
    ).order_by(ModelIdentityAsset.created_at, ModelIdentityAsset.id)))  # fmt: skip


def _set_draft(model: ModelIdentity, status: str | None, error: str | None = None) -> None:
    model.draft_status, model.draft_error = status, error
    model.processing_started_at = datetime.now(UTC) if status == "processing" else None
    if model.asset_version == 0 and status:
        model.status = status  # nothing approved yet: the draft is all there is


def _next_version(db: Session, model: ModelIdentity) -> int:
    used = db.scalar(select(func.max(ModelIdentityAsset.version)).where(ModelIdentityAsset.model_id == model.id))
    return max(used or 0, model.asset_version, model.draft_version or 0) + 1


def _drop_version(db: Session, model: ModelIdentity, version: int) -> list[str]:
    """Remove a draft nobody used. Returns the files to delete after the commit: those no other version shares."""
    keys = {a.storage_key for a in assets(db, model.id, version)}
    db.execute(text("DELETE FROM model_identity_assets WHERE model_id = :m AND version = :v"),
               {"m": model.id, "v": version})  # fmt: skip
    kept = set(db.scalars(select(ModelIdentityAsset.storage_key).where(ModelIdentityAsset.storage_key.in_(keys))))
    return sorted(keys - kept)


def delete_files(keys: list[str]) -> None:
    for key in keys:
        try:
            storage.delete_key(key)
        except Exception:
            log.warning("could not delete a model identity file", exc_info=True)


def ensure_draft(db: Session, model: ModelIdentity) -> int:
    """The draft to edit. Without one, the approved photos are copied into a new draft (same files)."""
    if model.archived_at is not None:
        raise AppError("model_archived", "Restore this model before changing its photos", 409)
    if model.draft_version is not None:
        return model.draft_version
    version = _next_version(db, model)
    ids: dict[uuid.UUID, uuid.UUID] = {}
    rows = [a for a in assets(db, model.id, model.asset_version) if a.asset_type in ("original", "crop")]
    for a in sorted(rows, key=lambda a: a.asset_type != "original"):
        copy = ModelIdentityAsset(**{c.key: getattr(a, c.key) for c in ModelIdentityAsset.__table__.columns
                                     if c.key not in ("id", "created_at")})  # fmt: skip
        copy.id, copy.version = uuid.uuid4(), version
        copy.source_asset_id = ids.get(a.source_asset_id)
        ids[a.id] = copy.id
        db.add(copy)
        db.flush()
    model.draft_version = version
    _set_draft(model, "needs_review")
    return version


def add_upload(db: Session, model_id: uuid.UUID, data: bytes, content_type: str, role: str) -> tuple[str | None, list[str]]:
    """Store one upload and queue its processing. role "sheet" starts a fresh draft from that sheet; any other role
    adds (or replaces) one view of the current draft. The same file twice is one upload.
    Returns (the key of the job added or None, files to delete after the commit)."""
    from app.workers import outbox

    if role != SHEET and role not in sheet.ROLES:
        raise AppError("unknown_view", "Choose what this photo shows", 422)
    try:
        with sheet.open_original(data) as im:
            width, height = im.size
    except sheet.SheetError as exc:
        raise AppError(exc.code, str(exc), 422) from exc
    model = get(db, model_id, lock=True)
    if model.archived_at is not None:
        raise AppError("model_archived", "Restore this model before changing its photos", 409)
    sha, dropped = _sha(data), []
    current = assets(db, model.id, model.draft_version) if model.draft_version else []
    originals = [a for a in current if a.asset_type == "original"]
    if any(a.sha256 == sha and a.viewing_angle == role for a in originals):
        return (reprocess(db, model_id), []) if model.draft_status == "failed" else (None, [])
    if role == SHEET:
        version = _next_version(db, model)
        if model.draft_version:
            dropped = _drop_version(db, model, model.draft_version)
        model.draft_version = version
    else:
        version = ensure_draft(db, model)
        if len(originals) >= MAX_ORIGINALS:
            raise AppError("too_many_photos", f"At most {MAX_ORIGINALS} uploads per model", 409)
        for a in assets(db, model.id, version):  # a new front photo replaces the old front view
            if a.asset_type == "crop" and a.viewing_angle == role and a.review_decision != "removed":
                a.review_decision, a.is_primary, a.is_thumbnail = "removed", False, False
    key = _key(model.id, version, storage.ALLOWED_TYPES[content_type])
    storage.put_bytes(key, data, content_type)
    db.add(ModelIdentityAsset(model_id=model.id, version=version, storage_key=key, asset_type="original",
                              viewing_angle=role, sha256=sha, width=width, height=height,
                              validation_status="valid", review_decision="added"))  # fmt: skip
    _set_draft(model, "processing")
    job = f"{JOB}:{model.id}:{version}:{sha[:16]}:{role}"
    outbox.add(db, job_type=JOB, kwargs={"model_id": str(model.id), "version": version}, queue="maintenance",
               logical_key=job)  # fmt: skip
    return job, dropped


# ---------------------------------------------------------------- processing (worker)
def _crop_fields(image: Image.Image, role: str, box, rotation: int) -> tuple[Image.Image, dict]:
    cut = sheet.crop(image, box, rotation)
    quality = faces.measure(np.asarray(cut)) if role in sheet.FACE_ROLES or role in ("back", "other") else {}
    return cut, {"quality": quality, "width": cut.width, "height": cut.height}


def _judge(role: str, quality: dict, flags: list[str]) -> tuple[str, list[str]]:
    """(validation_status, flags) of one crop. A back view, a detail or the palette needs no face."""
    flags = [f for f in flags if f not in ("no_face", "several_faces", "face_too_small", "face_in_back_view")]
    n = quality.get("faces", 0)
    if role in sheet.FACE_ROLES:
        if n == 0 and not role.endswith("profile"):
            flags.append("no_face")
        elif n > 1:
            flags.append("several_faces")
        elif n == 1 and quality["face_px"] < faces.MIN_IDENTITY_PX:
            flags.append("face_too_small")
    elif role == "back" and n:
        flags.append("face_in_back_view")
    blocking = set(flags) - {"trimmed_overlap", "face_too_small"}
    return ("review" if blocking else "valid"), flags


def _choose_defaults(crops: list[ModelIdentityAsset]) -> None:
    """Main portrait and thumbnail, unless the reviewer already chose: the close-up, else the clearest usable face."""
    live = [c for c in crops if c.review_decision != "removed"]
    usable = [c for c in live if c.viewing_angle in sheet.FACE_ROLES and not faces.portrait_problems(c.quality)]

    def rank(c):
        order = sheet.PORTRAIT_ROLES.index(c.viewing_angle) if c.viewing_angle in sheet.PORTRAIT_ROLES else 9
        return (order, -c.quality.get("face_px", 0))

    best = min(usable, key=rank, default=None)
    if best and not any(c.is_primary for c in live):
        best.is_primary = True
    if best and not any(c.is_thumbnail for c in live):
        best.is_thumbnail = True


def _flag_other_people(crops: list[ModelIdentityAsset], pixels: dict[uuid.UUID, np.ndarray]) -> None:
    """Every view should show the person of the main portrait. A number below the limit is a reason to look."""
    main = next((c for c in crops if c.is_primary and c.id in pixels), None)
    if main is None:
        return
    ref = faces.locate(pixels[main.id])
    for c in crops:
        if c is main or c.id not in pixels or c.quality.get("face_px", 0) < COMPARE_PX:
            continue
        score, why = faces.similarity(pixels[main.id], ref, pixels[c.id], faces.locate(pixels[c.id]))
        c.quality = {**c.quality, "same_person_score": score, **({"same_person_note": why} if why else {})}
        c.flags = [f for f in c.flags if f != "different_person"]
        if score is not None and score < DIFFERENT_PERSON:
            c.flags, c.validation_status = [*c.flags, "different_person"], "review"


def process(model_id: uuid.UUID, version: int) -> str:
    """Cut the views out of every upload of the draft that has none yet. Safe to run twice or at the same time: only
    one run writes, the other's files are removed."""
    with sync_session() as db:
        model = db.get(ModelIdentity, model_id)
        if model is None or model.draft_version != version or model.draft_status != "processing":
            return "skipped"
        rows = assets(db, model_id, version)
    done = {a.source_asset_id for a in rows if a.asset_type == "crop"}
    todo = [a for a in rows if a.asset_type == "original" and a.id not in done]
    new: list[ModelIdentityAsset] = []
    pixels: dict[uuid.UUID, np.ndarray] = {}
    error = None
    try:
        for original in todo:
            image = sheet.open_original(storage.get_bytes(original.storage_key))
            if original.viewing_angle == SHEET:
                regions = sheet.propose(image)
                if not regions:
                    error = "No views were recognised on this sheet. Draw them by hand."
            else:
                regions = [sheet.Region(original.viewing_angle, (0.0, 0.0, 1.0, 1.0), 1.0)]
            for r in regions:
                cut, fields = _crop_fields(image, r.role, r.box, 0)
                status, flags = _judge(r.role, fields["quality"], r.flags)
                data = _png(cut)
                x, y, w, h = r.box
                asset = ModelIdentityAsset(
                    id=uuid.uuid4(), model_id=model_id, version=version, storage_key=_key(model_id, version, "png"),
                    asset_type="crop", viewing_angle=r.role, source_asset_id=original.id, confidence=r.confidence,
                    crop_box={"x": x, "y": y, "w": w, "h": h, "rotation": 0}, flags=flags, validation_status=status,
                    review_decision="proposed", sha256=_sha(data), is_primary=False, is_thumbnail=False, **fields,
                )  # fmt: skip
                storage.put_bytes(asset.storage_key, data)
                new.append(asset)
                if r.role in sheet.FACE_ROLES:
                    pixels[asset.id] = np.asarray(cut)
        for a in rows:  # a view added later is compared with the portrait that is already there
            if new and a.asset_type == "crop" and a.is_primary and a.review_decision != "removed":
                pixels[a.id] = np.asarray(sheet.open_original_crop(storage.get_bytes(a.storage_key)))
    except Exception as exc:
        delete_files([a.storage_key for a in new])
        reason = str(exc) if isinstance(exc, sheet.SheetError) else "The photo could not be processed. Try again."
        log.exception("processing of model identity %s failed", model_id)
        with sync_session() as db:
            model = get(db, model_id, lock=True)
            if model.draft_version == version and model.draft_status == "processing":
                _set_draft(model, "failed", reason)
        return "failed"

    with sync_session() as db:
        model = get(db, model_id, lock=True)
        current = assets(db, model_id, version)
        if (model.draft_version != version or model.draft_status != "processing"
                or {a.source_asset_id for a in current if a.asset_type == "crop"} != done):  # fmt: skip
            orphans = [a.storage_key for a in new]
        else:
            orphans = []
            crops = [a for a in current if a.asset_type == "crop"]
            _choose_defaults([*crops, *new])
            _flag_other_people([*crops, *new], pixels)
            db.add_all(new)
            waiting = {a.id for a in current if a.asset_type == "original"} - {a.id for a in todo} - done
            if not waiting:  # an upload that arrived meanwhile has its own job
                _set_draft(model, "needs_review", error)
    delete_files(orphans)
    return "skipped" if orphans else "done"


def requeue_stuck() -> int:
    """Processing whose worker died: queue it again (called by maintenance.sweep)."""
    from app.workers import outbox

    keys = []
    with sync_session() as db:
        for m in db.scalars(select(ModelIdentity).where(
            ModelIdentity.draft_status == "processing",
            ModelIdentity.processing_started_at < datetime.now(UTC) - STUCK_AFTER,
        ).with_for_update(skip_locked=True)):  # fmt: skip
            m.processing_started_at = datetime.now(UTC)
            key = outbox.recovery_key(f"{JOB}:{m.id}")
            outbox.add(db, job_type=JOB, kwargs={"model_id": str(m.id), "version": m.draft_version},
                       queue="maintenance", logical_key=key)  # fmt: skip
            keys.append(key)
    outbox.nudge(*keys)
    return len(keys)


def reprocess(db: Session, model_id: uuid.UUID) -> str:
    """Throw the draft's proposals away and cut the views again from the same uploads. Returns the job's key."""
    from app.workers import outbox

    model = get(db, model_id, lock=True)
    if model.draft_status == "processing":
        raise AppError("still_processing", "These photos are still being processed", 409)
    version = ensure_draft(db, model)
    crops = [a for a in assets(db, model.id, version) if a.asset_type == "crop"]
    for a in crops:
        db.delete(a)
    _set_draft(model, "processing")
    key = outbox.recovery_key(f"{JOB}:{model.id}")
    outbox.add(db, job_type=JOB, kwargs={"model_id": str(model.id), "version": version}, queue="maintenance",
               logical_key=key)  # fmt: skip
    return key


# ---------------------------------------------------------------- review
def save_regions(db: Session, model_id: uuid.UUID, regions: list[dict]) -> None:
    """The reviewer's complete list of views for the draft. region: {id?, source_asset_id, role, box: {x,y,w,h},
    rotation, is_primary, is_thumbnail, reviewed}. reviewed: the reviewer looked at a flagged view and keeps it. A view that is no longer listed is removed (its row stays as a record)."""
    model = get(db, model_id, lock=True)
    if model.draft_status == "processing":
        raise AppError("still_processing", "These photos are still being processed", 409)
    if sum(r["is_primary"] for r in regions) > 1 or sum(r["is_thumbnail"] for r in regions) > 1:
        raise AppError("one_only", "Choose one main portrait and one thumbnail", 422)
    if model.draft_version is None:
        raise AppError("no_draft", "Start editing first", 409)
    rows = {a.id: a for a in assets(db, model.id, model.draft_version)}
    originals: dict[uuid.UUID, Image.Image] = {}
    seen = set()
    live: list[tuple[ModelIdentityAsset, dict]] = []
    for r in regions:
        row = rows.get(r.get("id")) if r.get("id") else None
        if r.get("id") and (row is None or row.asset_type != "crop" or row.id in seen):
            raise AppError("unknown_region", "This view no longer exists. Reload and try again.", 409)
        source = row.source_asset_id if row else r["source_asset_id"]
        if source not in rows or rows[source].asset_type != "original":
            raise AppError("unknown_region", "The photo of this view no longer exists. Reload and try again.", 409)
        if r["role"] not in sheet.ROLES:
            raise AppError("unknown_view", "Choose what this view shows", 422)
        box = {**{k: round(float(r["box"][k]), 5) for k in "xywh"}, "rotation": int(r["rotation"])}
        if row is not None:
            seen.add(row.id)
        if row is None or row.crop_box != box or row.viewing_angle != r["role"]:
            if source not in originals:
                originals[source] = sheet.open_original(storage.get_bytes(rows[source].storage_key))
            try:
                cut, fields = _crop_fields(originals[source], r["role"], [box[k] for k in "xywh"], box["rotation"])
            except sheet.SheetError as exc:
                raise AppError(exc.code, str(exc), 422) from exc
            data = _png(cut)
            status, flags = _judge(r["role"], fields["quality"], [])
            if row is None:
                row = ModelIdentityAsset(id=uuid.uuid4(), model_id=model.id, version=model.draft_version,
                                         asset_type="crop", source_asset_id=source, review_decision="added")  # fmt: skip
                db.add(row)
            else:
                row.review_decision = "edited"
            row.storage_key = _key(model.id, model.draft_version, "png")
            storage.put_bytes(row.storage_key, data)
            row.sha256, row.crop_box, row.viewing_angle = _sha(data), box, r["role"]
            row.flags, row.validation_status, row.confidence = flags, status, None
            for k, v in fields.items():
                setattr(row, k, v)
        elif row.review_decision in ("proposed", "removed"):
            row.review_decision = "accepted"
        row.flags = [f for f in row.flags if f != "checked"] + (["checked"] if r.get("reviewed") else [])
        live.append((row, r))
    for row in rows.values():
        if row.asset_type == "crop":
            row.is_primary = row.is_thumbnail = False
            if row.id not in seen:
                row.review_decision = "removed"
    db.flush()  # clears the old main portrait before the new one is set (unique per version)
    for row, r in live:
        row.is_primary, row.is_thumbnail = r["is_primary"], r["is_thumbnail"]
    crops = [row for row, _ in live]
    pixels = {}
    if faces.comparison_available():
        for c in crops:
            if c.viewing_angle in sheet.FACE_ROLES and c.quality.get("face_px", 0) >= COMPARE_PX:
                pixels[c.id] = np.asarray(sheet.open_original_crop(storage.get_bytes(c.storage_key)))
    _flag_other_people(crops, pixels)
    _set_draft(model, "needs_review")


def approval_problems(model: ModelIdentity, rows: list[ModelIdentityAsset]) -> list[str]:
    """Codes of everything that still prevents approval; the UI has the wording."""
    if model.draft_version is None:
        return ["no_draft"]
    if model.draft_status != "needs_review":
        return ["not_processed"]
    crops = [a for a in rows if a.asset_type == "crop" and a.review_decision != "removed"]
    out = []
    main = next((c for c in crops if c.is_primary), None)
    if main is None:
        out.append("no_portrait")
    else:
        if main.viewing_angle not in sheet.FACE_ROLES:
            out.append("portrait_wrong_view")  # never a detail tile, a swatch or the back of the head
        out += [f"portrait_{p}" for p in faces.portrait_problems(main.quality)]
    thumb = next((c for c in crops if c.is_thumbnail), None)
    if thumb is None:
        out.append("no_thumbnail")
    elif thumb.viewing_angle not in sheet.FACE_ROLES or thumb.quality.get("faces") != 1:
        out.append("thumbnail_needs_one_face")
    # clears once the view is removed, recut, or kept on purpose
    if any({"different_person", "several_faces"} & set(c.flags) and "checked" not in c.flags for c in crops):
        out.append("possible_other_person")
    if model.authorization_status != "authorized":
        out.append("not_authorized")
    return out


def _thumbnail_png(rgb: np.ndarray) -> tuple[bytes, int, int]:
    """4:5 head and shoulders, 640 px wide at most."""
    face = faces.locate(rgb)
    H, W = rgb.shape[:2]
    x, y, w, h = face.box
    cw = min(W, H * 0.8, 2.3 * w)
    ch = cw / 0.8
    x0 = min(max(0, x + w / 2 - cw / 2), W - cw)
    y0 = min(max(0, y + h * 0.5 - ch * 0.46), H - ch)
    im = Image.fromarray(rgb).crop(tuple(round(v) for v in (x0, y0, x0 + cw, y0 + ch)))
    im.thumbnail((640, 800), Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    im.save(buf, format="WEBP", quality=88)
    return buf.getvalue(), im.width, im.height


def _back_of_head(rgb: np.ndarray) -> np.ndarray | None:
    """Head and hair of a standing back view: the top of the figure down to where the neck is narrowest."""
    H, W = rgb.shape[:2]
    if H < W * 1.3:  # already a close crop of the head
        return faces.on_plain_background(rgb)
    side = min(W, round(H * 0.19))
    top = rgb[: round(H * 0.19)]
    mask = sheet._foreground(rgb)[: top.shape[0]]
    xs = np.nonzero(mask[: max(1, round(H * 0.12))].any(axis=0))[0]
    if len(xs) == 0:
        return None
    cx = (xs.min() + xs.max()) / 2
    x0 = int(min(max(0, cx - side / 2), W - side))
    crop = top[:, x0 : x0 + side]
    if min(crop.shape[:2]) < 60:
        return None
    k = 768 / max(crop.shape[:2])
    return cv2.resize(faces.on_plain_background(crop), None, fx=k, fy=k, interpolation=cv2.INTER_CUBIC)


def approve(db: Session, model_id: uuid.UUID, version: int, *, activate: bool) -> ModelIdentity:
    """The reviewer confirmed that every view shows one person (the API requires that). Makes the images customers and
    the image model get, then switches the model to this version."""
    model = get(db, model_id, lock=True)
    if model.asset_version == version and model.draft_version is None:
        return model  # the same approval twice
    if model.draft_version != version:
        raise AppError("draft_changed", "The photos changed since you opened them. Reload and review again.", 409)
    rows = assets(db, model.id, version)
    problems = approval_problems(model, rows)
    if problems:
        raise AppError("not_approvable", "These photos cannot be approved yet", 409, {"problems": problems})
    crops = [a for a in rows if a.asset_type == "crop" and a.review_decision != "removed"]
    main = next(c for c in crops if c.is_primary)

    def store(kind: str, source: ModelIdentityAsset, data: bytes, w: int, h: int, ext: str, mime: str, **extra):
        key = _key(model.id, version, ext)
        storage.put_bytes(key, data, mime)
        db.add(ModelIdentityAsset(model_id=model.id, version=version, storage_key=key, asset_type=kind,
                                  viewing_angle=source.viewing_angle, source_asset_id=source.id, sha256=_sha(data),
                                  width=w, height=h, validation_status="valid", review_decision="accepted",
                                  **extra))  # fmt: skip

    for c in crops:
        if c.review_decision == "proposed":
            c.review_decision = "accepted"
        if c.is_thumbnail:
            store("thumbnail", c, *_thumbnail_png(np.asarray(sheet.open_original_crop(storage.get_bytes(c.storage_key)))),
                  "webp", "image/webp")  # fmt: skip
        if c.viewing_angle in IDENTITY_ROLES or c.viewing_angle == "back" or c is main:
            rgb = np.asarray(sheet.open_original_crop(storage.get_bytes(c.storage_key)))
            if c.viewing_angle == "back":
                head, quality = _back_of_head(rgb), {}
            else:
                face = faces.locate(rgb)
                if face is None or (c is not main and face.box[2] < faces.MIN_ANGLE_PX):
                    continue
                head = faces.head_image(rgb, face)
                quality = {"yaw": face.yaw, "face_px": face.box[2]}
            if head is not None:
                store("head", c, _png(head), head.shape[1], head.shape[0], "png", "image/png", quality=quality,
                      flags=["main"] if c is main else [])  # fmt: skip
    model.primary_asset_id = main.id
    model.asset_version, model.draft_version, model.status = version, None, "ready"
    _set_draft(model, None)
    model.is_active = model.is_active or activate
    return model


def discard_draft(db: Session, model_id: uuid.UUID) -> list[str]:
    model = get(db, model_id, lock=True)
    if model.draft_version is None:
        return []
    keys = _drop_version(db, model, model.draft_version)
    model.draft_version = None
    _set_draft(model, None)
    if model.asset_version == 0:
        model.status = "needs_review"
    return keys


def purge(db: Session, model_id: uuid.UUID) -> list[str]:
    """Delete every photo of an archived model whose authorisation was withdrawn. The row stays for past shoots."""
    model = get(db, model_id, lock=True)
    if model.archived_at is None or model.authorization_status != "revoked":
        raise AppError("not_purgeable", "Archive the model and withdraw its authorisation first", 409)
    keys = sorted(set(db.scalars(select(ModelIdentityAsset.storage_key).where(ModelIdentityAsset.model_id == model.id))))
    model.primary_asset_id = None
    db.flush()
    db.execute(text("DELETE FROM model_identity_assets WHERE model_id = :m"), {"m": model.id})
    model.asset_version, model.draft_version, model.status, model.is_active = 0, None, "needs_review", False
    _set_draft(model, None)
    return keys


def reorder(db: Session, ids: list[uuid.UUID]) -> None:
    for i, model_id in enumerate(ids):
        db.execute(update(ModelIdentity).where(ModelIdentity.id == model_id).values(sort_order=i))
