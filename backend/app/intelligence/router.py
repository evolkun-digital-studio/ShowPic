"""Administrator-only intelligence controls and authorized source ingestion."""
import uuid
from datetime import UTC, datetime
from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field, StrictBool
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.errors import AppError, not_found
from app.core.security import CurrentAdmin, permit
from app.db.models import AuditLog, GenerationFeedback, LearningRun, Output
from app.db.session import get_db
from app.intelligence.events import default_flags
from app.intelligence.fashion_models import FashionCrawlRun, FashionObservation, FashionSource, FashionTrend
from app.intelligence.fashion_schema import ObservationImport
from app.intelligence.fashion_sources import import_observations
from app.intelligence.models import GenerationLearningEvent, IntelligenceControl

router = APIRouter(prefix='/v1/admin/intelligence', tags=['AI Intelligence'])


def require_enabled():
    if not settings.intelligence_enabled:
        raise AppError('intelligence_disabled', 'Apply intelligence migrations and configure INTELLIGENCE_ENABLED to use this section.', 503)


@router.get('')
async def overview(admin: CurrentAdmin = Depends(permit("intelligence.view")), db: AsyncSession = Depends(get_db)):
    if not settings.intelligence_enabled:
        return {'status': 'disabled', 'metrics': None}
    from app.intelligence.learning_models import IntelligenceModelVersion, LearningCheckpoint
    def count(entity, *conditions):
        return select(func.count()).select_from(entity).where(*conditions).scalar_subquery()
    # One round trip keeps the dashboard inexpensive behind the Supabase pooler.
    columns = {
        'events': count(GenerationLearningEvent), 'observations': count(FashionObservation),
        'sources': count(FashionSource), 'trends': count(FashionTrend),
        'eligible_events': count(GenerationLearningEvent, GenerationLearningEvent.training_eligible.is_(True)),
        'generations': count(Output), 'failed_generations': count(Output, Output.status == 'failed'),
        'successful_generations': count(Output, Output.status.in_(('ready', 'needs_review'))),
        'feedback': count(GenerationFeedback, GenerationFeedback.deleted_at.is_(None)),
        'training_examples': count(GenerationFeedback, GenerationFeedback.deleted_at.is_(None),
                                   GenerationFeedback.label.is_not(None)),
        'active_models': count(LearningRun, LearningRun.status == 'active'),
        'shadow_models': count(LearningCheckpoint, LearningCheckpoint.model_version_id.is_not(None)),
        'outfit_recommendations': count(Output, Output.generation_meta['outfit_plan']['selected'].astext.is_not(None)),
        'pending_events': count(GenerationLearningEvent, GenerationLearningEvent.status == 'pending'),
        'shadow_predictions': count(GenerationLearningEvent,
            GenerationLearningEvent.payload['shadow_prediction'].astext.is_not(None)),
    }
    metrics = dict((await db.execute(select(*(value.label(key) for key, value in columns.items())))).mappings().one())
    latest = (await db.execute(select(
        select(func.max(GenerationLearningEvent.created_at)).scalar_subquery().label('learning_event'),
        func.greatest(select(func.max(IntelligenceModelVersion.created_at)).scalar_subquery(),
                      select(func.max(LearningRun.created_at)).scalar_subquery()).label('model_training'),
        select(func.max(FashionCrawlRun.started_at)).scalar_subquery().label('fashion_crawl'),
    ))).mappings().one()
    return {'status': 'available', 'metrics': metrics,
            'latest': dict(latest),
            'neural_inference': 'unverified', 'real_world_quality_improvement': 'unmeasured'}


@router.get('/settings')
async def controls(admin: CurrentAdmin = Depends(permit("intelligence.view")), db: AsyncSession = Depends(get_db)):
    require_enabled()
    row = await db.get(IntelligenceControl, 1)
    if row is None:
        raise AppError('migration_required', 'Intelligence controls have not been initialized.', 503)
    return {'revision': row.revision, 'flags': {**default_flags(), **row.flags}}


class ControlPatch(BaseModel):
    model_config = ConfigDict(extra='forbid')
    expected_revision: int = Field(ge=1)
    flags: dict[str, StrictBool] = Field(max_length=20)


@router.patch('/settings')
async def change_controls(body: ControlPatch, admin: CurrentAdmin = Depends(permit("intelligence.configure")),
                          db: AsyncSession = Depends(get_db)):
    require_enabled()
    if set(body.flags) - set(default_flags()):
        raise AppError('unknown_setting', 'Unknown intelligence setting.', 422)
    supported = {'event_collection', 'human_approval_required', 'embedding_extraction', 'crawler', 'trend_analysis',
                 'online_learning', 'feedback_learning', 'shadow_inference', 'auto_styling', 'fashion_rag',
                 'personalization', 'scheduled_training'}
    if any(value and key not in supported for key, value in body.flags.items()):
        raise AppError('feature_not_validated', 'This automation is not yet available for activation.', 409)
    if body.flags.get('human_approval_required') is False:
        raise AppError('approval_required', 'Unvalidated automation requires human approval.', 409)
    row = await db.get(IntelligenceControl, 1, with_for_update=True)
    if row is None:
        raise AppError('migration_required', 'Apply intelligence migrations.', 503)
    if row.revision != body.expected_revision:
        raise AppError('stale_revision', 'Reload the saved settings and try again.', 409)
    before = {**default_flags(), **row.flags}
    row.flags, row.revision = {**before, **body.flags}, row.revision + 1
    row.updated_at = datetime.now(UTC)
    db.add(AuditLog(actor_id=admin.user_id, entity='intelligence_controls', entity_id='1',
                    action='intelligence_settings_changed', before=before, after=row.flags))
    await db.commit()
    return {'revision': row.revision, 'flags': row.flags}


class SourceCreate(BaseModel):
    model_config = ConfigDict(extra='forbid')
    name: str = Field(min_length=1, max_length=120)
    connector: Literal['met_open_access', 'approved_dataset']
    license: str = Field(min_length=1, max_length=100)
    terms_url: str = Field(max_length=500, pattern=r'^https://[^\s]+$')
    metadata_retrieval: Literal[True]
    training_allowed: bool = False
    independence_group: str | None = Field(default=None, max_length=100, pattern=r'^[a-z0-9][a-z0-9._-]+$')


@router.post('/sources', status_code=201)
async def register_source(body: SourceCreate, admin: CurrentAdmin = Depends(permit("intelligence.configure")),
                          db: AsyncSession = Depends(get_db)):
    require_enabled()
    row = FashionSource(name=body.name, connector=body.connector, enabled=False,
        permissions={'license': body.license, 'terms_url': body.terms_url, 'metadata_retrieval': True,
                     'independence_group': body.independence_group,
                     'training_allowed': body.training_allowed, 'images_allowed': False,
                     'reviewed_by': str(admin.user_id), 'reviewed_at': datetime.now(UTC).isoformat()})
    db.add(row); await db.flush()
    db.add(AuditLog(actor_id=admin.user_id, entity='fashion_source', entity_id=str(row.id),
                    action='fashion_source_registered', after=row.permissions))
    await db.commit()
    return {'id': str(row.id), 'enabled': row.enabled}


@router.get('/sources')
async def sources(admin: CurrentAdmin = Depends(permit("intelligence.view")), db: AsyncSession = Depends(get_db)):
    require_enabled()
    rows = (await db.scalars(select(FashionSource).order_by(FashionSource.created_at.desc()).limit(100))).all()
    return [{'id': str(s.id), 'name': s.name, 'connector': s.connector, 'enabled': s.enabled,
             'permissions': s.permissions, 'last_success_at': s.last_success_at, 'failures': s.failures,
             'next_fetch_at': s.next_fetch_at} for s in rows]


@router.get('/sources/{source_id}/observations')
async def source_observations(source_id: uuid.UUID, admin: CurrentAdmin = Depends(permit("intelligence.view")),
                              db: AsyncSession = Depends(get_db)):
    require_enabled()
    if await db.get(FashionSource, source_id) is None:
        raise not_found('Fashion source')
    rows = (await db.scalars(select(FashionObservation).where(FashionObservation.source_id == source_id)
        .order_by(FashionObservation.collected_at.desc(), FashionObservation.id).limit(100))).all()
    return [{'id': str(row.id), 'external_id': row.external_id, 'source_url': row.source_url,
             'attributes': row.attributes, 'historical': row.historical, 'fixture': row.fixture,
             'published_at': row.published_at, 'collected_at': row.collected_at} for row in rows]


class SourcePatch(BaseModel):
    model_config = ConfigDict(extra='forbid')
    enabled: StrictBool


@router.patch('/sources/{source_id}')
async def change_source(source_id: uuid.UUID, body: SourcePatch, admin: CurrentAdmin = Depends(permit("intelligence.configure")),
                        db: AsyncSession = Depends(get_db)):
    require_enabled()
    row = await db.get(FashionSource, source_id, with_for_update=True)
    if row is None:
        raise not_found('Fashion source')
    before = {'enabled': row.enabled}
    row.enabled = body.enabled
    db.add(AuditLog(actor_id=admin.user_id, entity='fashion_source', entity_id=str(row.id),
                    action='fashion_source_changed', before=before, after={'enabled': row.enabled}))
    await db.commit()
    return {'id': str(row.id), 'enabled': row.enabled}


class ImportBatch(BaseModel):
    model_config = ConfigDict(extra='forbid')
    records: list[ObservationImport] = Field(min_length=1, max_length=200)


@router.post('/sources/{source_id}/import')
async def ingest(source_id: uuid.UUID, body: ImportBatch, admin: CurrentAdmin = Depends(permit("intelligence.operate")),
                 db: AsyncSession = Depends(get_db)):
    require_enabled()
    source = await db.get(FashionSource, source_id, with_for_update=True)
    if source is None:
        raise not_found('Fashion source')
    try:
        count = await db.run_sync(lambda session: import_observations(session, source,
                                      [record.model_dump() for record in body.records]))
    except ValueError as exc:
        raise AppError('invalid_import', str(exc), 422) from exc
    db.add(AuditLog(actor_id=admin.user_id, entity='fashion_source', entity_id=str(source_id),
                    action='fashion_observations_imported', after={'inserted': count, 'submitted': len(body.records)}))
    await db.commit()
    return {'inserted': count, 'duplicates': len(body.records) - count}


@router.post('/sources/{source_id}/crawl', status_code=202)
async def queue_crawl(source_id: uuid.UUID, admin: CurrentAdmin = Depends(permit("intelligence.operate")),
                      db: AsyncSession = Depends(get_db)):
    require_enabled()
    from app.intelligence.fashion_sources import permitted
    from app.workers import outbox
    source = await db.get(FashionSource, source_id)
    control = await db.get(IntelligenceControl, 1)
    if source is None:
        raise not_found('Fashion source')
    if not control or not control.flags.get('crawler') or not permitted(source):
        raise AppError('crawler_disabled', 'Enable the crawler and approve this source first.', 409)
    if source.connector != 'met_open_access':
        raise AppError('import_only', 'This source accepts authorized dataset imports.', 409)
    key = f'intelligence.crawl:{source.id}:{datetime.now(UTC).strftime("%Y%m%d%H")}'
    await db.run_sync(lambda session: outbox.add(session, job_type='intelligence.crawl_source',
        kwargs={'source_id': str(source_id)}, queue='intelligence', logical_key=key))
    await db.commit()
    return {'status': 'queued', 'job_key': key}


@router.get('/crawl-runs')
async def crawl_runs(admin: CurrentAdmin = Depends(permit("intelligence.view")), db: AsyncSession = Depends(get_db)):
    require_enabled()
    rows = (await db.scalars(select(FashionCrawlRun).order_by(FashionCrawlRun.started_at.desc()).limit(100))).all()
    return [{'id': str(r.id), 'source_id': str(r.source_id), 'status': r.status, 'records': r.records,
             'error_code': r.error_code, 'started_at': r.started_at, 'finished_at': r.finished_at} for r in rows]


@router.post('/trends/recalculate', status_code=202)
async def queue_trends(admin: CurrentAdmin = Depends(permit("intelligence.operate")), db: AsyncSession = Depends(get_db)):
    require_enabled()
    from app.workers import outbox
    control = await db.get(IntelligenceControl, 1)
    if not control or not control.flags.get('trend_analysis'):
        raise AppError('analysis_disabled', 'Enable trend analysis first.', 409)
    key = f'intelligence.trends:manual:{datetime.now(UTC).strftime("%Y%m%d%H%M")}'
    await db.run_sync(lambda session: outbox.add(session, job_type='intelligence.recalculate_trends',
        kwargs={}, queue='intelligence', logical_key=key))
    await db.commit()
    return {'status': 'queued', 'job_key': key}


@router.get('/trends')
async def trends(admin: CurrentAdmin = Depends(permit("intelligence.view")), db: AsyncSession = Depends(get_db)):
    require_enabled()
    rows = (await db.scalars(select(FashionTrend).order_by(FashionTrend.calculated_at.desc()).limit(200))).all()
    return [{'id': str(row.id), 'evidence': row.evidence, 'calculated_at': row.calculated_at,
             'valid_until': row.valid_until} for row in rows]


@router.get('/models')
async def models(admin: CurrentAdmin = Depends(permit("intelligence.view")), db: AsyncSession = Depends(get_db)):
    require_enabled()
    from app.intelligence.learning_models import IntelligenceModelVersion
    rows = (await db.scalars(select(IntelligenceModelVersion).order_by(
        IntelligenceModelVersion.created_at.desc()).limit(100))).all()
    return [{'id': str(r.id), 'workspace_id': str(r.workspace_id), 'sequence': r.sequence,
             'model_type': r.model_type, 'state': r.state, 'feature_version': r.feature_version,
             'examples': r.example_count, 'metrics': r.metrics, 'checksum': r.artifact_checksum,
             'previous_id': str(r.previous_id) if r.previous_id else None, 'created_at': r.created_at} for r in rows]


@router.post('/models/{version_id}/rollback')
async def rollback_model(version_id: uuid.UUID, admin: CurrentAdmin = Depends(permit("intelligence.operate")),
                         db: AsyncSession = Depends(get_db)):
    require_enabled()
    from app.intelligence.learning_models import IntelligenceModelVersion
    from app.intelligence.online import rollback
    version = await db.get(IntelligenceModelVersion, version_id)
    if version is None:
        raise not_found('Model version')
    try:
        result = await db.run_sync(lambda session: rollback(session, version.workspace_id, version_id))
    except ValueError as exc:
        raise AppError('rollback_refused', str(exc), 409) from exc
    db.add(AuditLog(actor_id=admin.user_id, workspace_id=version.workspace_id, entity='intelligence_model',
                    entity_id=str(version_id), action='shadow_model_rollback', after=result))
    await db.commit()
    return result


@router.get('/quality-analytics')
async def quality_analytics(admin: CurrentAdmin = Depends(permit("intelligence.view")), db: AsyncSession = Depends(get_db)):
    require_enabled()
    from app.intelligence.diagnostics import summary
    return await db.run_sync(summary)


@router.get('/health')
async def component_health(admin: CurrentAdmin = Depends(permit("intelligence.view")), db: AsyncSession = Depends(get_db)):
    require_enabled()
    from app.intelligence.operations import health
    return await health(db)


@router.get('/jobs')
async def jobs(admin: CurrentAdmin = Depends(permit("intelligence.view")), db: AsyncSession = Depends(get_db)):
    require_enabled()
    rows = (await db.scalars(select(GenerationLearningEvent).where(
        GenerationLearningEvent.status != 'processed').order_by(
        GenerationLearningEvent.created_at.desc()).limit(100))).all()
    return [{'id': str(row.id), 'event_type': row.event_type, 'status': row.status,
             'attempts': row.attempts, 'last_error': row.last_error, 'created_at': row.created_at,
             'retry_eligible': bool(row.last_error and row.attempts < 5)} for row in rows]


class OperationRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    action: Literal['process_pending', 'retry_failed', 'generate_embeddings', 'train_evaluate']


@router.post('/actions', status_code=202)
async def run_operation(body: OperationRequest, admin: CurrentAdmin = Depends(permit("intelligence.operate")),
                        db: AsyncSession = Depends(get_db)):
    require_enabled()
    from app.intelligence.operations import queue_operation
    result = await db.run_sync(lambda session: queue_operation(session, body.action))
    db.add(AuditLog(actor_id=admin.user_id, entity='intelligence_operations', entity_id=body.action,
                    action='intelligence_operation_queued', after=result))
    await db.commit()
    return result


@router.get('/training-history')
async def training_history(admin: CurrentAdmin = Depends(permit("intelligence.view")), db: AsyncSession = Depends(get_db)):
    require_enabled()
    rows = (await db.scalars(select(LearningRun).order_by(LearningRun.created_at.desc()).limit(100))).all()
    return [{'id': str(row.id), 'status': row.status, 'reason': row.reason,
             'examples': len(row.feedback_ids), 'metrics': row.metrics, 'created_at': row.created_at} for row in rows]
