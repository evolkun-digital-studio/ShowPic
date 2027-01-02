"""Bounded administrator operations; existing consumers enforce consent again at execution."""
import asyncio
import importlib.util
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select, text

from app.core.config import settings
from app.core.errors import AppError
from app.db.models import Apparel, LearningRun, LearningSettings, Workspace
from app.intelligence.embeddings import MODELS, discover, read_manifest
from app.intelligence.events import default_flags
from app.intelligence.fashion_models import FashionSource
from app.intelligence.learning_models import LearningCheckpoint
from app.intelligence.models import GarmentEmbedding, GenerationLearningEvent, IntelligenceControl


async def health(db):
    control = await db.get(IntelligenceControl, 1)
    flags = {**default_flags(), **(control.flags if control else {})}
    switch = await db.get(LearningSettings, 1)
    heartbeat = switch.worker_heartbeat_at if switch else None
    models = await db.scalar(select(func.count()).select_from(LearningCheckpoint).where(
        LearningCheckpoint.model_version_id.is_not(None)))
    sources = await db.scalar(select(func.count()).select_from(FashionSource).where(FashionSource.enabled.is_(True)))
    embeddings = await db.scalar(select(func.count()).select_from(GarmentEmbedding))
    ranking = await db.scalar(select(func.count()).select_from(LearningRun).where(LearningRun.status == 'active'))
    vector = await db.scalar(text("SELECT extversion FROM pg_extension WHERE extname = 'vector'"))
    await db.commit()  # release the scarce database connection before broker checks
    components = {}
    # Each encoder has its own reviewed directory (embeddings.discover); the API only reads manifests here; the
    # intelligence worker loads and verifies the weights when it embeds.
    found = await asyncio.to_thread(discover, settings.intelligence_embedding_model_dir)
    dependencies = all(importlib.util.find_spec(name) is not None for name in ('torch', 'transformers'))
    for family, spec in MODELS.items():
        manifest = read_manifest(found[family].directory) if family in found else None
        status, reason = 'NOT CONFIGURED', ('No reviewed local model directory for this encoder. '
                                            'Run app.scripts.fetch_embedding_models.')
        if manifest:
            status, reason = ('LOADING', 'Configured; inference has not been verified in this API process.') if dependencies else (
                'NOT INSTALLED', 'Optional torch/transformers dependencies are missing.')
        if manifest and dependencies and not flags['embedding_extraction']:
            status, reason = 'DISABLED', 'Embedding extraction is switched off.'
        components[spec.label] = {'status': status, 'detail': reason, 'inference_verified': False,
                                  'enabled': flags['embedding_extraction'], 'dependencies_installed': dependencies,
                                  'family': family, 'model_id': (manifest or {}).get('model_id') or spec.model_id,
                                  'revision': (manifest or {}).get('revision'),
                                  'dimension': (manifest or {}).get('dimension'),
                                  'purpose': spec.purpose}
    components['Outfit ranking model'] = {'status': 'ACTIVE' if ranking else 'INSUFFICIENT DATA',
        'detail': f'{ranking} validated active models; rule-based styling remains available.'}
    components['Online learning model'] = {'status': 'DISABLED' if not (switch and switch.enabled and flags['online_learning'])
        else 'ACTIVE' if models else 'INSUFFICIENT DATA', 'detail': f'{models} workspace shadow checkpoints.'}
    components['Garment scanner'] = {'status': 'ACTIVE' if settings.openai_api_key else 'NOT CONFIGURED',
        'detail': 'Provider configured; this health check does not make a paid inference call.'}
    components['Fashion crawler'] = {'status': 'DISABLED' if not flags['crawler'] else 'ACTIVE' if sources else 'NOT CONFIGURED',
        'detail': f'{sources} enabled approved sources.'}
    components['Quality evaluation service'] = {'status': 'ACTIVE',
        'detail': 'Deterministic checks are available. Unmeasured logo, colour and face checks remain UNKNOWN.'}
    services = {'database': {'status': 'ACTIVE'}, 'pgvector': {'status': 'ACTIVE' if vector else 'NOT INSTALLED', 'version': vector},
        'embeddings': {'status': 'ACTIVE' if embeddings else 'INSUFFICIENT DATA', 'records': embeddings},
        'learning_scheduler': {'status': 'DISABLED' if not (switch and switch.enabled) else 'ACTIVE' if heartbeat and heartbeat >= datetime.now(UTC) - timedelta(minutes=3)
                               else 'ERROR', 'last_heartbeat': heartbeat}}
    try:
        from app.core.redis import async_redis
        await asyncio.wait_for(async_redis.ping(), timeout=2)
        services['redis'] = {'status': 'ACTIVE'}
    except Exception:
        services['redis'] = {'status': 'ERROR'}
    try:
        if services['redis']['status'] != 'ACTIVE':
            raise RuntimeError('Broker health unavailable')
        from app.workers.celery_app import app
        queues = await asyncio.wait_for(asyncio.to_thread(
            lambda: app.control.inspect(timeout=1.5).active_queues() or {}), timeout=4)
        names = sorted({q['name'] for group in queues.values() for q in group})
        services['workers'] = {'status': 'ACTIVE' if 'intelligence' in names else 'ERROR', 'queues': names}
    except Exception:
        services['workers'] = {'status': 'ERROR', 'queues': []}
    return {'components': components, 'services': services}


def queue_operation(db, action):
    from app.workers import outbox
    control = db.get(IntelligenceControl, 1)
    flags = {**default_flags(), **(control.flags if control else {})}
    count = 0
    # A per-minute key bounds repeated clicks; the consumer also deduplicates each event.
    bucket = datetime.now(UTC).strftime('%Y%m%d%H%M')
    if action in {'process_pending', 'retry_failed'}:
        if not flags['event_collection']:
            raise AppError('collection_disabled', 'Enable operational event collection first.', 409)
        query = select(GenerationLearningEvent).where(GenerationLearningEvent.status == 'pending')
        query = query.where(GenerationLearningEvent.last_error.is_not(None), GenerationLearningEvent.attempts < 5) if action == 'retry_failed' else query.where(GenerationLearningEvent.last_error.is_(None))
        for event in db.scalars(query.order_by(GenerationLearningEvent.created_at).limit(100)):
            count += int(outbox.add(db, job_type='intelligence.process_event', kwargs={'event_id': str(event.id)},
                queue='intelligence', logical_key=f'intelligence.admin:{action}:{event.id}:{bucket}', workspace_id=event.workspace_id))
    elif action == 'generate_embeddings':
        if not flags['embedding_extraction']:
            raise AppError('embeddings_disabled', 'Enable embedding extraction first.', 409)
        from app.intelligence.retrieval import loaded_encoders
        spaces = [status['space'] for _, status in loaded_encoders().values()]
        if not spaces:
            raise AppError('encoder_unavailable', 'Configure reviewed local model files and dependencies first.', 409)
        # Candidate selection is bounded; extract_garment rechecks current consent and model-space duplicates.
        # A garment qualifies while any loaded encoder has no vector for it yet.
        have = select(func.count(func.distinct(GarmentEmbedding.space))).where(
            GarmentEmbedding.garment_id == Apparel.id, GarmentEmbedding.space.in_(spaces)).scalar_subquery()
        query = select(Apparel).join(Workspace, Workspace.id == Apparel.workspace_id).where(
            Apparel.clean_key.is_not(None), Workspace.ml_consent.is_(True), have < len(spaces)).limit(100)
        for garment in db.scalars(query):
            count += int(outbox.add(db, job_type='intelligence.embed_garment', kwargs={'garment_id': str(garment.id)},
                queue='intelligence', logical_key=f'intelligence.admin:embed:{garment.id}:{bucket}', workspace_id=garment.workspace_id))
    else:
        switch = db.get(LearningSettings, 1)
        if not switch or not switch.enabled or not flags['scheduled_training']:
            raise AppError('training_disabled', 'Enable master learning and scheduled training first.', 409)
        count = int(outbox.add(db, job_type='maintenance.learning', kwargs={}, queue='intelligence',
                              logical_key=f'intelligence.admin:train:{bucket}'))
    return {'status': 'queued' if count else 'no_eligible_jobs', 'queued': count, 'action': action}
