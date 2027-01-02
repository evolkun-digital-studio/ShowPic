"""Database-backed feedback, bounded CPU training and consent-aware recommendation serving."""

import hashlib
import json
import logging
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, func, select, text, update
from sqlalchemy.dialects.postgresql import insert

from app.core.config import settings
from app.db.models import (
    GenerationFeedback,
    GlobalWeakness,
    LearningRun,
    LearningSettings,
    Output,
    OutputAttempt,
    Shoot,
    Workspace,
)
from app.db.session import sync_session
from app.learning import model

log = logging.getLogger(__name__)


def image_version(output) -> str:
    return hashlib.sha256(f"{output.image_key}:{output.redo_count}".encode()).hexdigest()


def context(db, workspace_id, *, lock=False):
    query = select(LearningSettings).where(LearningSettings.id == 1)
    if lock:
        query = query.with_for_update(read=True)
    switch = db.scalar(query.execution_options(populate_existing=True))
    if switch is None or not switch.enabled:
        return None
    query = select(Workspace).where(Workspace.id == workspace_id)
    if lock:
        # Serialize preference/consent writers without conflicting with foreign-key KEY SHARE
        # locks held by outbox rows. No primary key is ever changed by this operation.
        query = query.with_for_update(key_share=True)
    ws = db.scalar(query.execution_options(populate_existing=True))
    if (ws is None or not ws.ml_consent or ws.ml_consent_at is None
            or ws.consent_policy_version != settings.ml_consent_policy_version):
        return None
    return switch, ws


def switched_on(db) -> bool:
    return bool(db.scalar(select(LearningSettings.enabled).where(LearningSettings.id == 1)))


def retire_models(db, workspace_id):
    db.execute(update(LearningRun).where(LearningRun.workspace_id == workspace_id, LearningRun.status == "active")
               .values(status="retired", reason="Feedback changed or was withdrawn; revalidation required."))


def purge_workspace(db, workspace_id):
    if db.scalar(text("SELECT to_regclass('public.intelligence_feedback_ratings')")):
        from app.intelligence.learning_models import FeedbackRating
        db.execute(delete(FeedbackRating).where(FeedbackRating.workspace_id == workspace_id))
    if db.scalar(text("SELECT to_regclass('public.customer_style_preferences')")):
        from app.intelligence.learning_models import CustomerStylePreference
        db.execute(delete(CustomerStylePreference).where(CustomerStylePreference.workspace_id == workspace_id))
    # Privacy cleanup must work even after optional inference/learning is disabled in configuration.
    if db.scalar(text("SELECT to_regclass('public.generation_learning_events')")):
        from app.intelligence.models import GarmentEmbedding, GenerationLearningEvent
        db.execute(delete(GarmentEmbedding).where(GarmentEmbedding.workspace_id == workspace_id))
        db.execute(update(GenerationLearningEvent).where(GenerationLearningEvent.workspace_id == workspace_id)
                   .values(training_eligible=False))
    if db.scalar(text("SELECT to_regclass('public.intelligence_model_versions')")):
        from app.intelligence.learning_models import IntelligenceModelVersion, LearningCheckpoint
        from app.workers import outbox
        keys = list(db.scalars(select(IntelligenceModelVersion.artifact_key).where(
            IntelligenceModelVersion.workspace_id == workspace_id)))
        for offset in range(0, len(keys), 1000):
            outbox.add(db, job_type='intelligence.delete_model_artifacts',
                kwargs={'workspace_id': str(workspace_id), 'keys': keys[offset:offset + 1000]}, queue='intelligence',
                logical_key=f'intelligence.purge:{workspace_id}:{uuid.uuid4()}', workspace_id=workspace_id)
        db.execute(delete(LearningCheckpoint).where(LearningCheckpoint.workspace_id == workspace_id))
        db.execute(delete(IntelligenceModelVersion).where(IntelligenceModelVersion.workspace_id == workspace_id))
    db.execute(delete(GenerationFeedback).where(GenerationFeedback.workspace_id == workspace_id))
    db.execute(delete(LearningRun).where(LearningRun.workspace_id == workspace_id))


KEEP_COMMENT = object()  # the caller says nothing about the comment: leave the saved one
CONFIG_KEYS = ("prompt_version", "preset", "preset_version", "prompt_mode", "style_reference", "reference_locked",
               "input_images", "style_strength", "corrections")  # fmt: skip


def generation_config(output) -> dict:
    """How the rated version was made. The full prompt and timings stay with its output_attempts row."""
    meta = output.generation_meta or {}
    locked = meta.get("locked") or {}
    from app.intelligence.fashion_schema import Component
    plan = meta.get('outfit_plan') or {}
    supporting = plan.get('selected') or {}
    try:
        components = [Component.model_validate(c).model_dump() for c in supporting.get('components', [])]
    except ValueError:
        components = []
    return {
        "provider": output.provider, "model": output.model,
        **({'supporting_outfit': {'components': components, 'version': plan.get('version')}} if components else {}),
        **{k: meta[k] for k in CONFIG_KEYS if k in meta},
        **({"locked": {k: v for k, v in locked.items() if isinstance(v, (str, bool, int, float))}} if locked else {}),
    }  # fmt: skip


def interpret_key(row) -> str:
    return f"learning.interpret_feedback:{row.id}:{row.revision}"


def _queue_interpretation(db, row) -> None:
    """In the saving transaction: a committed comment can never lose its job (app.workers.outbox)."""
    from app.workers import outbox

    if row.corrections_status == "pending":
        outbox.add(db, job_type="learning.interpret_feedback", kwargs={"feedback_id": str(row.id)}, queue="realtime",
                   logical_key=interpret_key(row), workspace_id=row.workspace_id)  # fmt: skip


def withdraw(db, output) -> None:
    """Delete everything said about this image, on every version. The content can be restored for a while
    (settings.feedback_undo_hours); until then nothing reads it."""
    now = datetime.now(UTC)
    if db.scalar(text("SELECT to_regclass('public.intelligence_feedback_ratings')")):
        from app.intelligence.learning_models import FeedbackRating
        db.execute(delete(FeedbackRating).where(FeedbackRating.workspace_id == output.workspace_id,
                                                FeedbackRating.output_id == output.id))
    for row in db.scalars(select(GenerationFeedback).where(GenerationFeedback.output_id == output.id).with_for_update()):
        if row.signals or row.comment or row.label is not None:
            row.undo = {"signals": row.signals, "comment": row.comment, "label": row.label}
            row.deleted_at = now
        row.signals, row.comment, row.label = [], None, None
        row.corrections, row.corrections_status = None, "none"
        row.revision += 1
    db.flush()


def restore(db, workspace_id, output) -> list[GenerationFeedback]:
    if not context(db, workspace_id, lock=True):
        return []
    rows = list(db.scalars(select(GenerationFeedback).where(
        GenerationFeedback.output_id == output.id, GenerationFeedback.undo.is_not(None),
    ).with_for_update()))  # fmt: skip
    for row in rows:
        row.signals, row.comment, row.label = row.undo["signals"], row.undo["comment"], row.undo["label"]
        row.undo, row.deleted_at, row.updated_at = None, None, datetime.now(UTC)
        row.revision += 1
        if row.comment:
            row.corrections_status = "pending"
        db.flush()
        _queue_interpretation(db, row)
    if rows:
        retire_models(db, workspace_id)
    return rows


def record(db, shoot, output, signals, *, source="explicit", locked=None, comment=KEEP_COMMENT, user_id=None):
    """Save a rating and/or comment for the current version. Returns the row, False when it may not be saved."""
    allowed = locked if locked is not None else context(db, shoot.workspace_id, lock=True)
    if not allowed or not shoot.Apparel_id or not output.image_key:
        return False
    switch, _ = allowed
    label = True if source == "keep" or "like" in signals else False if "dislike" in signals else None
    version = image_version(output)
    old = db.scalar(select(GenerationFeedback).where(
        GenerationFeedback.output_id == output.id, GenerationFeedback.image_version == version,
        GenerationFeedback.source == source,
    ))
    if comment is KEEP_COMMENT:
        comment = old.comment if old is not None else None
    if old is not None and old.signals == signals and old.label == label and old.comment == comment:
        return old
    rating_changed = old is None or old.signals != signals or old.label != label
    # Nothing to read without a comment: the buttons already are categories
    status = "pending" if comment else "none"
    said = {"comment": comment, "corrections": None, "corrections_status": status, "undo": None, "deleted_at": None}
    if user_id is not None:
        said["user_id"] = user_id
    attempt_id = db.scalar(select(OutputAttempt.id).where(
        OutputAttempt.output_id == output.id, OutputAttempt.outcome == "current"))  # fmt: skip
    db.execute(insert(GenerationFeedback).values(
        workspace_id=shoot.workspace_id, output_id=output.id, garment_id=shoot.Apparel_id,
        image_version=version, source=source, signals=signals, label=label, features=model.features(output),
        settings_revision=switch.revision, updated_at=datetime.now(UTC), shoot_id=shoot.id, attempt_id=attempt_id,
        reference_model_id=(output.generation_meta or {}).get("style_reference"),
        generation_config=generation_config(output), **said,
    ).on_conflict_do_update(
        constraint="uq_generation_feedback_version_source",
        set_={"signals": signals, "label": label, "features": model.features(output), "updated_at": datetime.now(UTC),
              "settings_revision": switch.revision, "revision": GenerationFeedback.revision + 1, **said},
    ))
    # An explicit correction/removal must immediately stop any model trained on the previous rating.
    if source == "explicit" and rating_changed:
        retire_models(db, shoot.workspace_id)
    row = db.scalar(select(GenerationFeedback).where(
        GenerationFeedback.output_id == output.id, GenerationFeedback.image_version == version,
        GenerationFeedback.source == source,
    ).execution_options(populate_existing=True))  # fmt: skip
    _queue_interpretation(db, row)
    if getattr(settings, "intelligence_enabled", False):
        try:
            with db.begin_nested():
                from app.intelligence.events import capture_feedback
                capture_feedback(db, row)
        except Exception:
            log.warning("Intelligence feedback event skipped; feedback remains saved", exc_info=True)
    return row


def record_implicit(db, shoot, output, source):
    try:
        with db.begin_nested():
            return record(db, shoot, output, [], source=source)
    except Exception:
        log.warning("Learning signal skipped; customer action continues", exc_info=True)
        return False


def examples_for(db, ws):
    rows = db.scalars(select(GenerationFeedback).where(
        GenerationFeedback.workspace_id == ws.id, GenerationFeedback.updated_at >= ws.ml_consent_at,
        GenerationFeedback.source.in_(("explicit", "keep")), GenerationFeedback.deleted_at.is_(None),
    ).order_by(GenerationFeedback.updated_at.desc(), GenerationFeedback.id).limit(settings.learning_max_examples)).all()
    chosen = {}
    for row in rows:
        key = (row.output_id, row.image_version)
        if key not in chosen or row.source == "explicit":
            chosen[key] = row
    examples = [
        {"id": str(r.id), "garment_id": str(r.garment_id), "features": r.features, "label": int(r.label),
         "weight": 1.0 if r.source == "explicit" else 0.3, "updated_at": r.updated_at.isoformat()}
        for r in chosen.values() if r.label is not None
    ]
    return sorted(examples, key=lambda e: e["id"])


def train_workspace(db, switch, ws):
    control = None
    if settings.intelligence_enabled:
        from app.intelligence.models import IntelligenceControl
        control = db.get(IntelligenceControl, 1)
        if not control or not control.flags.get('scheduled_training'):
            return
    examples = examples_for(db, ws)
    digest = hashlib.sha256(json.dumps(examples, sort_keys=True).encode()).hexdigest()
    previous = db.scalar(select(LearningRun).where(LearningRun.workspace_id == ws.id)
                         .order_by(LearningRun.created_at.desc()).limit(1))
    if previous and previous.dataset_hash == digest and previous.settings_revision == switch.revision:
        previous.checked_at = datetime.now(UTC)
        return
    if previous and previous.status == "active" and not set(previous.feedback_ids).issubset({e["id"] for e in examples}):
        retire_models(db, ws.id)
    status, coefficients, metrics, reason = model.evaluate(examples)
    if control and status == 'active' and (control.flags.get('human_approval_required', True)
                                           or not control.flags.get('automatic_deployment', False)):
        status, reason = 'shadow', 'Held-out evaluation passed; human deployment approval is required.'
    if status == "active":
        retire_models(db, ws.id)
    db.add(LearningRun(
        workspace_id=ws.id, settings_revision=switch.revision, dataset_hash=digest,
        feature_version=model.FEATURE_VERSION, status=status, coefficients=coefficients,
        feedback_ids=[e["id"] for e in examples], metrics=metrics, reason=reason,
    ))


def purge_deleted(db) -> None:
    db.execute(update(GenerationFeedback).where(
        GenerationFeedback.undo.is_not(None),
        GenerationFeedback.deleted_at < datetime.now(UTC) - timedelta(hours=settings.feedback_undo_hours),
    ).values(undo=None).execution_options(synchronize_session=False))  # fmt: skip


def refresh_weaknesses(db) -> int:
    """Problems that enough separate consenting workspaces and images report. Only counts leave a workspace: no text,
    user, image or workspace id. One that falls below the limits is removed, which also ends its use."""
    rated = """
        SELECT f.output_id, f.workspace_id, f.signals, f.corrections, f.corrections_status, g.category AS garment
        FROM generation_feedback f
        JOIN garments g ON g.id = f.garment_id
        JOIN workspaces w ON w.id = f.workspace_id
        WHERE f.source = 'explicit' AND (f.label IS NOT NULL OR f.comment IS NOT NULL)
          AND w.ml_consent AND w.consent_policy_version = :policy
          AND f.updated_at >= w.ml_consent_at AND f.updated_at >= now() - interval '90 days'
    """
    params = {"policy": settings.ml_consent_policy_version}
    totals = dict(db.execute(text(f"SELECT garment, count(DISTINCT output_id) FROM ({rated}) r GROUP BY 1"), params).all())
    seen: dict[tuple, tuple[set, set]] = {}
    # Interpreted comments and plain buttons are read the same way as for one customer (corrections.issues_of)
    from app.learning.corrections import issues_of

    for r in db.execute(text(rated + " AND (f.corrections IS NOT NULL OR jsonb_array_length(f.signals) > 1)"), params):
        for issue in issues_of(r):
            images, spaces = seen.setdefault((r.garment, issue["category"], issue["problem"]), (set(), set()))
            images.add(r.output_id)
            spaces.add(r.workspace_id)
    current = {(w.garment_category, w.category, w.problem): w for w in db.scalars(select(GlobalWeakness))}
    now = datetime.now(UTC)
    for key, (images, spaces) in seen.items():
        if (len(spaces) < settings.global_min_workspaces or len(images) < settings.global_min_images
                or len(images) < settings.global_min_share * totals[key[0]]):
            continue
        row = current.pop(key, None)
        if row is None:
            row = GlobalWeakness(garment_category=key[0], category=key[1], problem=key[2], enabled=False)
            db.add(row)
        row.images, row.workspaces, row.rated_images, row.updated_at = len(images), len(spaces), totals[key[0]], now
    for row in current.values():
        db.delete(row)
    db.flush()
    return db.scalar(select(func.count()).select_from(GlobalWeakness))


def tick():
    """One inexpensive maintenance job. No image/provider calls and no backfill from disabled periods."""
    with sync_session() as db:
        if not db.scalar(text("SELECT pg_try_advisory_xact_lock(70244188)")):
            return {"status": "busy"}
        purge_deleted(db)  # also while the switch is off: a deletion is a promise
        switch = db.scalar(select(LearningSettings).where(LearningSettings.id == 1).with_for_update())
        if not switch or not switch.enabled:
            return {"status": "off"}
        # Fair rotation: each workspace's most recent run orders the next batch. No repeatedly skipped workspaces.
        last_run = select(LearningRun.workspace_id, func.max(LearningRun.checked_at).label("last"))\
            .group_by(LearningRun.workspace_id).subquery()
        workspaces = db.scalars(select(Workspace).outerjoin(last_run, last_run.c.workspace_id == Workspace.id).where(
            Workspace.ml_consent.is_(True), Workspace.ml_consent_at.is_not(None),
            Workspace.consent_policy_version == settings.ml_consent_policy_version,
        ).order_by(last_run.c.last.asc().nullsfirst(), Workspace.id).limit(settings.learning_workspaces_per_tick)
            .with_for_update(of=Workspace, key_share=True)).all()
        for ws in workspaces:
            # Hooks collect future keep/redo events; explicit ratings are saved directly by the feedback API.
            train_workspace(db, switch, ws)
        try:
            with db.begin_nested():
                refresh_weaknesses(db)
        except Exception:
            log.warning("General weaknesses not refreshed", exc_info=True)
        switch.worker_heartbeat_at = datetime.now(UTC)
        switch.worker_revision = switch.revision
        return {"status": "collecting", "workspaces": len(workspaces)}


def learned_best(db, workspace_id, rows):
    try:
        with db.begin_nested():
            allowed = context(db, workspace_id)
            if not allowed:
                return None
            switch, ws = allowed
            if (switch.worker_revision != switch.revision or switch.worker_heartbeat_at is None
                    or switch.worker_heartbeat_at < datetime.now(UTC) - timedelta(minutes=3)):
                return None
            run = db.scalar(select(LearningRun).where(
                LearningRun.workspace_id == ws.id, LearningRun.status == "active",
                LearningRun.settings_revision == switch.revision, LearningRun.feature_version == model.FEATURE_VERSION,
            ).order_by(LearningRun.created_at.desc()).limit(1))
            if run is None or len(run.coefficients) != len(model.FEATURE_NAMES):
                return None
            # Cascading image/garment deletion must also invalidate a previously trained model immediately.
            remaining = db.scalar(select(func.count()).select_from(GenerationFeedback).where(
                GenerationFeedback.workspace_id == ws.id,
                GenerationFeedback.id.in_([uuid.UUID(i) for i in run.feedback_ids]),
                GenerationFeedback.source.in_(("explicit", "keep")),
                GenerationFeedback.deleted_at.is_(None),
                GenerationFeedback.label.is_not(None),
                GenerationFeedback.updated_at >= ws.ml_consent_at,
            ))
            if remaining != len(run.feedback_ids):
                return None
            return max(rows, key=lambda o: (float(model.probability(model.features(o), run.coefficients)), -o.position)).id if rows else None
    except Exception:
        log.warning("Learned recommendation unavailable; using QA ranking", exc_info=True)
        return None
