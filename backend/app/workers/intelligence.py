from app.workers.celery_app import app


@app.task(name='intelligence.process_event', autoretry_for=(Exception,), retry_backoff=True,
          retry_kwargs={'max_retries': 3})
def process_event(event_id):
    from app.intelligence.events import process_event as process
    return process(event_id)


@app.task(name='intelligence.embed_garment', autoretry_for=(Exception,), retry_backoff=True,
          retry_kwargs={'max_retries': 3})
def embed_garment(garment_id):
    import uuid
    from app.intelligence.retrieval import extract_garment
    return extract_garment(uuid.UUID(str(garment_id)))


@app.task(name='intelligence.crawl_source', autoretry_for=(OSError,), retry_backoff=True,
          retry_kwargs={'max_retries': 3})
def crawl_source(source_id):
    import uuid
    from app.intelligence.fashion_sources import crawl_source as crawl
    return crawl(uuid.UUID(str(source_id)))


@app.task(name='intelligence.recalculate_trends', autoretry_for=(Exception,), retry_backoff=True,
          retry_kwargs={'max_retries': 3})
def recalculate_trends():
    from app.intelligence.trends import recalculate
    return recalculate()


@app.task(name='intelligence.learn_event', autoretry_for=(Exception,), retry_backoff=True,
          retry_kwargs={'max_retries': 3})
def learn_event(event_id):
    import uuid
    from app.core.config import settings
    from app.db.session import sync_session
    from app.intelligence.models import GenerationLearningEvent
    from app.intelligence.online import update_from_event
    if not settings.intelligence_enabled:
        return 'disabled'
    with sync_session() as db:
        event = db.get(GenerationLearningEvent, uuid.UUID(str(event_id)), with_for_update=True)
        if event is None or event.status != 'processed':
            return 'unavailable'
        result = update_from_event(db, event)
        event.payload = {**event.payload, 'online_result': result}
        return result


@app.task(name='intelligence.delete_model_artifacts', autoretry_for=(Exception,), retry_backoff=True,
          retry_kwargs={'max_retries': 10})
def delete_model_artifacts(workspace_id, keys):
    import uuid
    from app.core import storage
    prefix = f'ws/{uuid.UUID(str(workspace_id))}/learning/models/'
    if len(keys) > 1000 or any(not key.startswith(prefix) or '..' in key or not key.endswith('.json') for key in keys):
        raise ValueError('INVALID_ARTIFACT_DELETION_SCOPE')
    for key in keys:
        storage.delete_key(key)
    return {'deleted': len(keys)}


@app.task(name='maintenance.intelligence')
def schedule_intelligence():
    from datetime import UTC, datetime
    from sqlalchemy import or_, select
    from app.core.config import settings
    from app.db.session import sync_session
    from app.intelligence.fashion_models import FashionSource
    from app.intelligence.fashion_sources import permitted
    from app.intelligence.models import IntelligenceControl
    from app.workers import outbox
    if not settings.intelligence_enabled:
        return 'disabled'
    now = datetime.now(UTC)
    with sync_session() as db:
        control = db.get(IntelligenceControl, 1)
        if control is None:
            return 'disabled'
        count = 0
        if control.flags.get('crawler'):
            sources = db.scalars(select(FashionSource).where(FashionSource.enabled.is_(True),
                FashionSource.connector == 'met_open_access',
                or_(FashionSource.next_fetch_at.is_(None), FashionSource.next_fetch_at <= now))
                .order_by(FashionSource.next_fetch_at.asc().nullsfirst()).limit(100)).all()
            for source in sources:
                if permitted(source):
                    count += int(outbox.add(db, job_type='intelligence.crawl_source',
                        kwargs={'source_id': str(source.id)}, queue='intelligence',
                        logical_key=f'intelligence.crawl:{source.id}:{now.strftime("%Y%m%d%H")}'))
        if control.flags.get('trend_analysis'):
            count += int(outbox.add(db, job_type='intelligence.recalculate_trends', kwargs={},
                queue='intelligence', logical_key=f'intelligence.trends:daily:{now.strftime("%Y%m%d")}'))
        if control.flags.get('online_learning') and control.flags.get('feedback_learning'):
            from app.intelligence.models import GenerationLearningEvent
            rows = db.scalars(select(GenerationLearningEvent).where(
                GenerationLearningEvent.status == 'processed', GenerationLearningEvent.training_eligible.is_(True),
                GenerationLearningEvent.event_type == 'customer_feedback',
                GenerationLearningEvent.payload['online_allowed_at_capture'].astext == 'true',
                GenerationLearningEvent.payload['online_result'].astext.is_(None))
                .order_by(GenerationLearningEvent.created_at).limit(100)).all()
            for event in rows:
                count += int(outbox.add(db, job_type='intelligence.learn_event', kwargs={'event_id': str(event.id)},
                    queue='intelligence', logical_key=f'intelligence.learn-recovery:{event.id}:{now.strftime("%Y%m%d%H%M")}',
                    workspace_id=event.workspace_id))
    return {'queued': count}
