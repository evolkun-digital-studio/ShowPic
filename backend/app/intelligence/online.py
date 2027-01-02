"""Actual incremental logistic SGD, isolated per workspace and always shadow-only.

Explicit/keep labels train output-acceptance from existing measured QA features. This
does not train fashion compatibility or the external image provider. Every update is
test-then-train; corrections rebuild deterministically from current authorized labels.
"""
import hashlib
import json
import math
import uuid
from datetime import UTC, datetime

import numpy as np
from sqlalchemy import delete, func, select

from app.core import storage
from app.core.config import settings
from app.db.models import GenerationFeedback, Workspace
from app.db.session import sync_session
from app.intelligence.learning_models import IntelligenceModelVersion, LearningCheckpoint
from app.intelligence.models import GenerationLearningEvent, IntelligenceControl
from app.learning import model
from app.learning.runtime import context

ALGORITHM = 'output-acceptance-logistic-sgd-v1'


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()


def inference_workspace(db, workspace_id, *, lock=False):
    query = select(Workspace).where(Workspace.id == workspace_id).execution_options(populate_existing=True)
    if lock:
        query = query.with_for_update(key_share=True)
    workspace = db.scalar(query)
    if (not workspace or not workspace.ml_consent or not workspace.ml_consent_at
            or workspace.consent_policy_version != settings.ml_consent_policy_version):
        return None
    return workspace


def examples(db, workspace):
    rows = db.scalars(select(GenerationFeedback).where(
        GenerationFeedback.workspace_id == workspace.id,
        GenerationFeedback.updated_at >= workspace.ml_consent_at,
        GenerationFeedback.source.in_(('explicit', 'keep')),
    ).order_by(GenerationFeedback.updated_at, GenerationFeedback.id).limit(settings.learning_max_examples + 1)).all()
    if len(rows) > settings.learning_max_examples:
        raise ValueError('INCREMENTAL_DATASET_CAPACITY_LIMIT')
    chosen = {}
    for row in rows:
        key = (row.output_id, row.image_version)
        old = chosen.get(key)
        if old is None or row.source == 'explicit' or old.source != 'explicit':
            chosen[key] = row
    result = []
    for row in chosen.values():
        if row.label is None or row.deleted_at is not None:
            continue
        x = np.asarray(row.features, dtype=float)
        if x.shape != (len(model.FEATURE_NAMES),) or not np.isfinite(x).all() or np.any(np.abs(x) > 1):
            continue
        result.append({'id': str(row.id), 'revision': row.revision, 'features': x.tolist(),
            'label': int(row.label), 'weight': 1.0 if row.source == 'explicit' else 0.3,
            'updated_at': row.updated_at.isoformat()})
    return sorted(result, key=lambda e: (e['updated_at'], e['id']))


def load_artifact(version):
    prefix = f'ws/{version.workspace_id}/learning/models/'
    if not version.artifact_key.startswith(prefix) or not version.artifact_key.endswith('.json'):
        raise ValueError('UNTRUSTED_MODEL_ARTIFACT')
    raw = storage.get_bytes(version.artifact_key)
    if len(raw) > 4_000_000 or hashlib.sha256(raw).hexdigest() != version.artifact_checksum:
        raise ValueError('MODEL_ARTIFACT_CHECKSUM_MISMATCH')
    artifact = json.loads(raw)
    coefficients = np.asarray(artifact.get('coefficients'), dtype=float)
    if (artifact.get('algorithm') != ALGORITHM or artifact.get('feature_version') != model.FEATURE_VERSION
            or coefficients.shape != (len(model.FEATURE_NAMES),) or not np.isfinite(coefficients).all()
            or artifact.get('workspace_id') != str(version.workspace_id)):
        raise ValueError('INVALID_MODEL_CHECKPOINT')
    return artifact


def fit_incremental(dataset, previous=None):
    signatures = {e['id']: hashlib.sha256(canonical(e)).hexdigest() for e in dataset}
    retained = previous and all(signatures.get(key) == value for key, value in previous['examples'].items())
    checkpoint = previous if retained else None
    coefficients = np.array(checkpoint['coefficients'] if checkpoint else np.zeros(len(model.FEATURE_NAMES)))
    learned = checkpoint['examples'] if checkpoint else {}
    seen = len(learned)
    loss = checkpoint['loss_sum'] if checkpoint else 0.0
    brier = checkpoint['brier_sum'] if checkpoint else 0.0
    updates = 0
    for example in dataset:
        if example['id'] in learned:
            continue
        x, y = np.asarray(example['features']), example['label']
        probability = float(model.probability(x, coefficients))
        loss -= y * math.log(max(1e-9, probability)) + (1 - y) * math.log(max(1e-9, 1 - probability))
        brier += (probability - y) ** 2
        rate = 0.15 / math.sqrt(1 + seen / 100)
        ridge = 0.001 * coefficients; ridge[0] = 0
        coefficients -= rate * ((probability - y) * example['weight'] * x + ridge)
        seen, updates = seen + 1, updates + 1
    return {'algorithm': ALGORITHM, 'feature_version': model.FEATURE_VERSION, 'coefficients': coefficients.tolist(),
            'examples': signatures, 'loss_sum': loss, 'brier_sum': brier,
            'metrics': {'examples': len(dataset), 'updates_this_run': updates, 'replayed': not bool(retained),
                        'prequential_log_loss': loss / seen if seen else None,
                        'prequential_brier': brier / seen if seen else None,
                        'validation': 'experimental_shadow_only', 'real_world_improvement': None}}


def update_from_event(db, event):
    controls = db.scalar(select(IntelligenceControl).where(IntelligenceControl.id == 1).with_for_update(read=True))
    if not (controls and controls.flags.get('online_learning') and controls.flags.get('feedback_learning')
            and event.training_eligible and event.event_type == 'customer_feedback'):
        return 'disabled_or_unlabelled'
    # All update/rollback paths take the same workspace lock. Safe under multiple Celery workers/poolers.
    allowed = context(db, event.workspace_id, lock=True)
    if (not allowed or event.payload.get('settings_revision') != allowed[0].revision
            or event.payload.get('consent_epoch') != allowed[1].ml_consent_at.isoformat()):
        return 'ineligible'
    pointer = db.get(LearningCheckpoint, event.workspace_id)
    if pointer and pointer.paused:
        return 'paused'
    version = db.get(IntelligenceModelVersion, pointer.model_version_id) if pointer and pointer.model_version_id else None
    if version and version.workspace_id != event.workspace_id:
        raise ValueError('CHECKPOINT_WORKSPACE_MISMATCH')
    dataset = examples(db, allowed[1])
    # Only labels captured/enrolled while online learning was authorized may update this model.
    eligible = db.scalars(select(GenerationLearningEvent).where(
        GenerationLearningEvent.workspace_id == event.workspace_id,
        GenerationLearningEvent.event_type == 'customer_feedback',
        GenerationLearningEvent.training_eligible.is_(True))).all()
    enrolled = {(e.payload.get('feedback_id'), e.payload.get('feedback_revision')) for e in eligible
        if e.payload.get('settings_revision') == allowed[0].revision
        and e.payload.get('consent_epoch') == allowed[1].ml_consent_at.isoformat()
        and e.payload.get('online_allowed_at_capture') is True}
    dataset = [e for e in dataset if (e['id'], e['revision']) in enrolled]
    if not dataset:
        return 'INSUFFICIENT_VERIFIED_TRAINING_DATA'
    digest = hashlib.sha256(canonical(dataset)).hexdigest()
    if version and version.dataset_hash == digest and version.settings_revision == allowed[0].revision:
        return 'duplicate'
    previous = (load_artifact(version) if version and version.feature_version == model.FEATURE_VERSION
                and version.settings_revision == allowed[0].revision and version.consent_epoch == allowed[1].ml_consent_at else None)
    artifact = fit_incremental(dataset, previous)
    artifact['workspace_id'] = str(event.workspace_id)
    raw, version_id = canonical(artifact), uuid.uuid4()
    key = f'ws/{event.workspace_id}/learning/models/{version_id}.json'
    # UUID key + conditional write never overwrites the only good checkpoint. JSON contains no executable code.
    storage.internal.put_object(Bucket=settings.s3_bucket, Key=key, Body=raw,
                                ContentType='application/json', IfNoneMatch='*')
    sequence = 1 + (db.scalar(select(func.max(IntelligenceModelVersion.sequence)).where(
        IntelligenceModelVersion.workspace_id == event.workspace_id)) or 0)
    candidate = IntelligenceModelVersion(id=version_id, workspace_id=event.workspace_id,
        previous_id=version.id if version else None, sequence=sequence, state='SHADOW',
        feature_version=model.FEATURE_VERSION, settings_revision=allowed[0].revision,
        consent_epoch=allowed[1].ml_consent_at, dataset_hash=digest, example_count=len(dataset),
        artifact_key=key, artifact_checksum=hashlib.sha256(raw).hexdigest(), metrics=artifact['metrics'])
    db.add(candidate); db.flush()
    if pointer is None:
        pointer = LearningCheckpoint(workspace_id=event.workspace_id)
        db.add(pointer)
    pointer.model_version_id, pointer.updated_at = version_id, datetime.now(UTC)
    return {'status': 'updated_shadow', 'model_version': str(version_id), 'examples': len(dataset),
            'prediction_before': None if previous is None else float(model.probability(dataset[-1]['features'], previous['coefficients'])),
            'prediction_after': float(model.probability(dataset[-1]['features'], artifact['coefficients']))}


def predict(db, workspace_id, features):
    if not settings.intelligence_enabled:
        return None
    workspace = inference_workspace(db, workspace_id)
    controls = db.get(IntelligenceControl, 1)
    if not workspace or not controls or not controls.flags.get('shadow_inference'):
        return None
    pointer = db.get(LearningCheckpoint, workspace_id)
    version = db.get(IntelligenceModelVersion, pointer.model_version_id) if pointer and pointer.model_version_id else None
    if (version is None or version.workspace_id != workspace_id or version.feature_version != model.FEATURE_VERSION
            or version.consent_epoch != workspace.ml_consent_at):
        return None
    artifact = load_artifact(version)
    # Stale/corrected/withdrawn labels stop inference before the queued rebuild executes.
    current = {e['id']: hashlib.sha256(canonical(e)).hexdigest() for e in examples(db, workspace)}
    if any(current.get(key) != value for key, value in artifact['examples'].items()):
        return None
    x = np.asarray(features, dtype=float)
    if x.shape != (len(model.FEATURE_NAMES),) or not np.isfinite(x).all():
        raise ValueError('INVALID_INFERENCE_FEATURES')
    return {'probability': float(model.probability(x, artifact['coefficients'])), 'mode': 'shadow',
            'model_type': version.model_type, 'model_version': str(version.id), 'calibrated': False}


def rollback(db, workspace_id, version_id):
    workspace = inference_workspace(db, workspace_id, lock=True)
    if not workspace:
        raise ValueError('LEARNING_CONSENT_REQUIRED')
    version = db.get(IntelligenceModelVersion, version_id)
    if (version is None or version.workspace_id != workspace_id or version.feature_version != model.FEATURE_VERSION
            or version.consent_epoch != workspace.ml_consent_at):
        raise ValueError('INCOMPATIBLE_ROLLBACK')
    artifact = load_artifact(version)
    current = {e['id']: hashlib.sha256(canonical(e)).hexdigest() for e in examples(db, workspace)}
    if any(current.get(key) != value for key, value in artifact['examples'].items()):
        raise ValueError('ROLLBACK_LABEL_REVALIDATION_REQUIRED')
    pointer = db.get(LearningCheckpoint, workspace_id)
    if pointer is None:
        raise ValueError('CHECKPOINT_MISSING')
    pointer.model_version_id, pointer.paused, pointer.updated_at = version.id, True, datetime.now(UTC)
    return {'status': 'rolled_back_shadow', 'model_version': str(version.id), 'learning_paused': True}
