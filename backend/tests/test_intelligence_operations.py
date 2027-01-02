import uuid

import pytest
from sqlalchemy import text

from app.core.config import settings
from app.db.session import sync_session
from app.intelligence.models import GenerationLearningEvent, IntelligenceControl
from tests.conftest import admin_headers, signup

pytestmark = pytest.mark.asyncio(loop_scope='session')


async def test_dashboard_operations_require_real_admin_and_respect_switches(client, monkeypatch):
    monkeypatch.setattr(settings, 'intelligence_enabled', True)
    for path in ('', '/settings', '/health', '/jobs', '/training-history'):
        assert (await client.get('/v1/admin/intelligence' + path)).status_code == 401
    customer = await signup(client, f'operations-customer-{uuid.uuid4().hex}@example.com')
    assert (await client.get('/v1/admin/intelligence', headers=customer)).status_code in (401, 403)
    admin = await admin_headers(client)
    response = await client.get('/v1/admin/intelligence', headers=admin)
    assert response.status_code == 200, response.text
    assert response.json()['status'] == 'available'
    assert response.json()['metrics']['generations'] >= 0
    assert 'model_training' in response.json()['latest']
    with sync_session() as db:
        control = db.get(IntelligenceControl, 1)
        control.flags = {**control.flags, 'event_collection': False, 'scheduled_training': False,
                         'embedding_extraction': False}
    for action in ('process_pending', 'retry_failed', 'generate_embeddings', 'train_evaluate'):
        assert (await client.post('/v1/admin/intelligence/actions', headers=admin,
                                json={'action': action})).status_code == 409
    assert (await client.post('/v1/admin/intelligence/actions', headers=admin,
                            json={'action': 'deploy'})).status_code == 422
    with sync_session() as db:
        control = db.get(IntelligenceControl, 1)
        control.flags = {**control.flags, 'event_collection': True}
    response = await client.post('/v1/admin/intelligence/actions', headers=admin, json={'action': 'process_pending'})
    assert response.status_code == 202, response.text
    assert response.json()['queued'] >= 0
    assert (await client.get('/v1/admin/intelligence/jobs', headers=admin)).status_code == 200
    assert (await client.get('/v1/admin/intelligence/training-history', headers=admin)).status_code == 200


async def test_health_keeps_optional_models_separate_from_operational_dashboard(client, monkeypatch):
    monkeypatch.setattr(settings, 'intelligence_enabled', True)
    monkeypatch.setattr(settings, 'intelligence_embedding_model_dir', '')
    admin = await admin_headers(client)
    response = await client.get('/v1/admin/intelligence/health', headers=admin)
    assert response.status_code == 200, response.text
    result = response.json()
    assert result['services']['database']['status'] == 'ACTIVE'
    assert result['services']['redis']['status'] == 'ACTIVE'
    assert result['services']['pgvector']['status'] == 'ACTIVE'
    assert result['components']['DINOv2']['status'] in ('DISABLED', 'NOT CONFIGURED')
    assert result['components']['DINOv2']['inference_verified'] is False


async def test_broker_outage_is_an_individual_health_state_not_a_dashboard_failure(client, monkeypatch):
    from unittest.mock import AsyncMock, Mock
    from app.core.redis import async_redis
    from app.workers.celery_app import app
    monkeypatch.setattr(settings, 'intelligence_enabled', True)
    admin = await admin_headers(client)
    inspect_workers = Mock(side_effect=AssertionError('Do not inspect workers when Redis is down'))
    monkeypatch.setattr(app.control, 'inspect', inspect_workers)
    monkeypatch.setattr(async_redis, 'ping', AsyncMock(side_effect=ConnectionError('fixture broker outage')))
    response = await client.get('/v1/admin/intelligence/health', headers=admin)
    assert response.status_code == 200, response.text
    assert response.json()['services']['redis']['status'] == 'ERROR'
    assert response.json()['services']['workers']['status'] == 'ERROR'
    assert response.json()['services']['database']['status'] == 'ACTIVE'
    inspect_workers.assert_not_called()


async def test_retry_only_requeues_eligible_failures_and_deduplicates_clicks(client, monkeypatch):
    from tests.test_learning_runtime import add_pair
    from app.db.models import Workspace
    monkeypatch.setattr(settings, 'intelligence_enabled', True)
    admin = await admin_headers(client)
    with sync_session() as db:
        control = db.get(IntelligenceControl, 1)
        control.flags = {**control.flags, 'event_collection': True}
        ws = Workspace(name='isolated retry fixture')
        db.add(ws); db.flush()
        shoot, pair = add_pair(db, ws.id)
        event_ids = []
        for attempts in (2, 5):
            row = GenerationLearningEvent(workspace_id=ws.id, output_id=pair[0].id, shoot_id=shoot.id,
                event_key=uuid.uuid4().hex, event_type='generation_completed', status='pending',
                attempts=attempts, last_error='FixtureFailure', payload={})
            db.add(row); db.flush(); event_ids.append(row.id)
    first = await client.post('/v1/admin/intelligence/actions', headers=admin, json={'action': 'retry_failed'})
    assert first.status_code == 202, first.text
    assert first.json()['queued'] >= 1
    second = await client.post('/v1/admin/intelligence/actions', headers=admin, json={'action': 'retry_failed'})
    assert second.json()['queued'] == 0
    with sync_session() as db:
        for event_id, expected in zip(event_ids, (1, 0)):
            assert db.scalar(text("SELECT count(*) FROM job_outbox WHERE logical_key LIKE :key"),
                             {'key': f'intelligence.admin:retry_failed:{event_id}:%'}) == expected
