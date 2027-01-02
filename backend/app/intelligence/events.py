"""Transaction-bound metadata events. Never calls providers or changes credits."""
import hashlib
import logging
import math
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import String, select
from sqlalchemy.dialects.postgresql import insert

from app.core.config import settings
from app.db.models import Apparel, Output, OutputAttempt, Shoot, TrainingConsent
from app.db.session import sync_session
from app.intelligence.models import (GenerationFailureEvent, GenerationFeatureSnapshot,
    GenerationLearningEvent, GenerationQualityScore, IntelligenceControl)

log = logging.getLogger(__name__)
SAFE = {'model', 'provider', 'prompt_version', 'prompt_hash', 'category', 'subcategory', 'status',
        'qa_score', 'timings', 'generate_ms', 'provider_latency_ms', 'qa_ms', 'task_ms', 'total_ms',
        'output_id', 'shoot_id', 'garment_id', 'reference_id', 'model_id', 'model_version', 'redo_count',
        'feedback_id', 'feedback_revision', 'signals', 'label', 'source', 'schema_version',
        'checks', 'name', 'verdict', 'mandatory', 'metric', 'threshold', 'calibrated', 'producer',
        'quality_report', 'cost_usd', 'training_consent', 'ml_consent', 'feature_version', 'failure_code'}
SAFE |= {'training_allowed_at_capture', 'settings_revision', 'consent_epoch', 'source_timestamp', 'reconciled'}
SAFE.add('online_allowed_at_capture')
SAFE |= {'stars', 'preferred'}
SAFE.add('preference_features')


def default_flags():
    return {name: name in ('event_collection', 'human_approval_required') for name in ('event_collection', 'feedback_learning',
        'online_learning', 'crawler', 'trend_analysis', 'auto_styling', 'personalization', 'fashion_rag',
        'quality_analysis', 'automatic_repair', 'scheduled_training', 'shadow_inference',
        'automatic_deployment', 'human_approval_required', 'embedding_extraction')}


def bounded_facts(value, depth=0):
    if depth > 5:
        return None
    if isinstance(value, dict):
        return {k: bounded_facts(v, depth + 1) for k, v in value.items() if k in SAFE}
    if isinstance(value, (list, tuple)):
        return [bounded_facts(v, depth + 1) for v in value[:64]]
    if isinstance(value, str):
        return value[:240]
    if value is None or isinstance(value, (bool, int)):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    return None


def _enabled(db):
    if not getattr(settings, 'intelligence_enabled', False):
        return False
    control = db.get(IntelligenceControl, 1)
    return bool(control and control.flags.get('event_collection', True))


def _capture(db, output, shoot, event_type, payload, key):
    from app.workers import outbox
    event_id = uuid.uuid4()
    event_id = db.scalar(insert(GenerationLearningEvent).values(id=event_id,
        workspace_id=shoot.workspace_id, output_id=output.id, shoot_id=shoot.id,
        event_key=key, event_type=event_type, version=1, payload=bounded_facts(payload),
        training_eligible=False, status='pending', attempts=0).on_conflict_do_nothing(
            constraint='uq_intelligence_event_key').returning(GenerationLearningEvent.id))
    if event_id is None:
        return db.scalar(select(GenerationLearningEvent.id).where(
            GenerationLearningEvent.workspace_id == shoot.workspace_id,
            GenerationLearningEvent.event_key == key))
    outbox.add(db, job_type='intelligence.process_event', kwargs={'event_id': str(event_id)},
        queue='intelligence', logical_key=f'intelligence.event:{event_id}', workspace_id=shoot.workspace_id)
    return event_id


def capture_output(db, output_id, event_type, *, extra=None, event_key=None):
    if not getattr(settings, 'intelligence_enabled', False):
        return None
    try:
        with db.begin_nested():
            if not _enabled(db):
                return None
            output = db.get(Output, output_id, populate_existing=True)
            if output is None:
                return None
            shoot = db.get(Shoot, output.shoot_id)
            if shoot is None or shoot.workspace_id != output.workspace_id:
                return None
            garment = db.get(Apparel, shoot.Apparel_id) if shoot.Apparel_id else None
            attempt = db.scalar(select(OutputAttempt).where(OutputAttempt.output_id == output.id)
                                .order_by(OutputAttempt.attempt_no.desc()).limit(1))
            meta = output.generation_meta or {}
            from app.learning.runtime import context
            from app.learning import model as preference_model
            allowed = context(db, shoot.workspace_id)
            source_time = (extra or {}).get('source_timestamp') or (
                output.updated_at.isoformat() if output.updated_at else None)
            try:
                since_consent = bool(allowed and source_time and datetime.fromisoformat(source_time) >= allowed[1].ml_consent_at)
            except (TypeError, ValueError):
                since_consent = False
            payload = {'output_id': str(output.id), 'shoot_id': str(shoot.id),
                'garment_id': str(shoot.Apparel_id) if shoot.Apparel_id else None,
                'category': garment.category if garment else None, 'status': output.status,
                'provider': output.provider, 'model': output.model, 'qa_score': output.qa_score,
                'cost_usd': float(output.cost_usd or 0),
                'model_id': (meta.get('identity') or {}).get('model_id'),
                'model_version': (meta.get('identity') or {}).get('model_version'),
                'prompt_hash': hashlib.sha256((output.prompt or '').encode()).hexdigest(),
                'prompt_version': meta.get('prompt_version'), 'reference_id': meta.get('style_reference'),
                'redo_count': output.redo_count, 'timings': attempt.timings if attempt else {},
                'preference_features': preference_model.features(output), 'feature_version': preference_model.FEATURE_VERSION,
                'quality_report': (output.qa_details or {}).get('quality_report'), **bounded_facts(extra or {})}
            payload.update(training_allowed_at_capture=bool(allowed and since_consent and not payload.get('reconciled')),
                settings_revision=allowed[0].revision if allowed else None,
                consent_epoch=allowed[1].ml_consent_at.isoformat() if allowed else None,
                source_timestamp=source_time)
            control = db.get(IntelligenceControl, 1)
            payload['online_allowed_at_capture'] = bool(payload['training_allowed_at_capture'] and control
                and control.flags.get('online_learning') and control.flags.get('feedback_learning'))
            key = event_key or f'{output.id}:{output.redo_count}:{event_type}'
            return _capture(db, output, shoot, str(event_type)[:64], payload, key[:240])
    except Exception:
        log.warning('Intelligence event capture skipped; business operation continues', exc_info=True)
        return None


def capture_feedback(db, feedback):
    return capture_output(db, feedback.output_id, 'customer_feedback',
        event_key=f'feedback:{feedback.id}:{feedback.revision}', extra={
            'feedback_id': str(feedback.id), 'feedback_revision': feedback.revision,
            'source_timestamp': feedback.updated_at.isoformat(),
            'signals': feedback.signals, 'label': feedback.label, 'source': feedback.source})


def _process_event(event_id):
    if not getattr(settings, 'intelligence_enabled', False):
        return 'disabled'
    from app.learning.runtime import context
    with sync_session() as db:
        event = db.scalar(select(GenerationLearningEvent).where(
            GenerationLearningEvent.id == uuid.UUID(str(event_id))).with_for_update())
        if event is None or event.status == 'processed':
            return 'skipped'
        if not _enabled(db):
            return 'disabled'
        allowed = context(db, event.workspace_id)
        if not (allowed and event.payload.get('training_allowed_at_capture') is True
                and event.payload.get('settings_revision') == allowed[0].revision
                and event.payload.get('consent_epoch') == allowed[1].ml_consent_at.isoformat()):
            allowed = None
        consent = db.get(TrainingConsent, event.workspace_id) if allowed else None
        # Metadata-only eligible memory. Raw images/text require the additional agreement.
        raw_consent = bool(allowed and consent and consent.granted_at >= allowed[1].ml_consent_at
                           and consent.policy_version == settings.training_consent_policy_version)
        payload = dict(event.payload)
        payload.update(ml_consent=bool(allowed), training_consent=raw_consent)
        if event.event_type == 'generation_completed' and payload.get('preference_features'):
            try:
                with db.begin_nested():
                    from app.intelligence.online import predict
                    from app.learning.model import FEATURE_VERSION
                    prediction = (predict(db, event.workspace_id, payload['preference_features'])
                                  if payload.get('feature_version') == FEATURE_VERSION else None)
                    if prediction is not None:
                        payload['shadow_prediction'] = prediction
            except Exception:
                log.warning('Optional shadow prediction unavailable; operational event continues')
        event.payload = payload
        event.training_eligible = bool(allowed)
        event.attempts += 1
        event.last_error = None
        db.add(GenerationFeatureSnapshot(event_id=event.id, workspace_id=event.workspace_id,
                                         schema_version='operational-v1', features=payload))
        db.add(GenerationQualityScore(event_id=event.id, workspace_id=event.workspace_id,
                                     measurements=payload.get('quality_report') or {}))
        from app.intelligence.diagnostics import measured_failures
        failures = measured_failures(payload.get('quality_report'))
        if event.event_type not in ('generation_cancelled', 'cancelled') and (payload.get('status') == 'failed' or failures):
            db.add(GenerationFailureEvent(event_id=event.id, workspace_id=event.workspace_id,
                failure_code=str(payload.get('failure_code') or (failures[0]['code'] if failures else 'GENERATION_FAILED'))[:100]))
        event.status, event.processed_at = 'processed', datetime.now(UTC)
        if event.training_eligible and event.event_type == 'customer_feedback' and payload.get('online_allowed_at_capture'):
            from app.workers import outbox
            outbox.add(db, job_type='intelligence.learn_event', kwargs={'event_id': str(event.id)},
                       queue='intelligence', logical_key=f'intelligence.learn:{event.id}', workspace_id=event.workspace_id)
        return 'processed'


def process_event(event_id):
    if not getattr(settings, 'intelligence_enabled', False):
        return 'disabled'
    try:
        return _process_event(event_id)
    except Exception as exc:
        with sync_session() as db:
            event = db.get(GenerationLearningEvent, uuid.UUID(str(event_id)), with_for_update=True)
            if event and event.status != 'processed':
                event.attempts += 1
                event.last_error = type(exc).__name__[:100]
        raise


def recover_events():
    if not getattr(settings, 'intelligence_enabled', False):
        return 0
    from app.workers import outbox
    from sqlalchemy import text
    with sync_session() as db:
        if not _enabled(db):
            return 0
        # Operational reconciliation never retrospectively enrolls training data. The original
        # consent/switch state cannot be reconstructed from the current workspace row.
        terminal = db.scalars(select(Output).where(
            Output.status.in_(('ready', 'needs_review', 'failed')),
            Output.updated_at >= datetime.now(UTC) - timedelta(days=7),
            ~select(GenerationLearningEvent.id).where(
                GenerationLearningEvent.output_id == Output.id,
                GenerationLearningEvent.payload['redo_count'].astext == Output.redo_count.cast(String),
                GenerationLearningEvent.event_type.in_(('generated', 'rejected', 'regenerated', 'failed',
                    'cancelled', 'generation_cancelled', 'generation_rejected',
                    'generation_regenerated', 'generation_completed', 'generation_failed'))).exists()
        ).order_by(Output.updated_at.desc()).limit(100)).all()
        recovered = 0
        for output in terminal:
            captured = capture_output(db, output.id, 'generation_failed' if output.status == 'failed' else 'generation_completed',
                event_key=f'reconcile:{output.id}:{output.redo_count}', extra={'reconciled': True,
                    'source_timestamp': output.updated_at.isoformat()})
            recovered += int(captured is not None)
        rows = db.scalars(select(GenerationLearningEvent).where(
            GenerationLearningEvent.status == 'pending',
            GenerationLearningEvent.created_at < datetime.now(UTC) - timedelta(minutes=5))
                          .order_by(GenerationLearningEvent.created_at)
                          .limit(100)).all()
        for row in rows:
            pending = db.scalar(text("SELECT id FROM job_outbox WHERE published_at IS NULL "
                                     "AND job_type='intelligence.process_event' "
                                     "AND payload->>'event_id'=:id LIMIT 1"), {'id': str(row.id)})
            if pending:
                continue
            added = outbox.add(db, job_type='intelligence.process_event', kwargs={'event_id': str(row.id)},
                queue='intelligence', logical_key=f'intelligence.recover:{row.id}:{int(datetime.now(UTC).timestamp()) // 300}',
                workspace_id=row.workspace_id)
            recovered += int(added)
        return recovered
