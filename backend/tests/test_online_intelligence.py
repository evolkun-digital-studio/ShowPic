"""Synthetic consented labels prove software updates, never real-world fashion improvement."""
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime

import pytest
from sqlalchemy import func, select

from app.core.config import settings
from app.db.models import GenerationFeedback, LearningSettings, Workspace
from app.db.session import sync_session
from app.intelligence.events import process_event
from app.intelligence.learning_models import IntelligenceModelVersion, LearningCheckpoint
from app.intelligence.models import GenerationLearningEvent, IntelligenceControl
from app.intelligence.online import load_artifact, predict, rollback
from app.learning import model, runtime
from app.workers.intelligence import learn_event
from tests.test_learning_runtime import add_pair, learning_switch, workspace

pytestmark = pytest.mark.asyncio(loop_scope='session')


@pytest.fixture(autouse=True)
def enable_shadow(database, monkeypatch):
    monkeypatch.setattr(settings, 'intelligence_enabled', True)
    with sync_session() as db:
        row = db.get(IntelligenceControl, 1)
        row.flags = {**row.flags, 'event_collection': True, 'feedback_learning': True,
                     'online_learning': True, 'shadow_inference': True}


def event_for(feedback):
    with sync_session() as db:
        return db.scalar(select(GenerationLearningEvent.id).where(
            GenerationLearningEvent.event_key == f'feedback:{feedback.id}:{feedback.revision}'))


async def test_actual_update_checkpoint_reload_duplicate_off_and_rollback(client, tmp_path):
    owner, wid = await workspace(client)
    with sync_session() as db:
        shoot, pair = add_pair(db, wid)
        pair[1].qa_details = pair[0].qa_details
    first_path = f'/v1/shoots/{shoot.id}/outputs/{pair[0].id}/feedback'
    assert (await client.put(first_path, headers=owner, json={'signals': ['like'], 'expected_redo_count': 0})).status_code == 200
    with sync_session() as db:
        first = db.scalar(select(GenerationFeedback).where(GenerationFeedback.output_id == pair[0].id))
        x = list(first.features)
    first_event = event_for(first)
    assert process_event(first_event) == 'processed'
    result = learn_event(str(first_event))
    assert result['status'] == 'updated_shadow', result
    with sync_session() as db:
        pointer = db.get(LearningCheckpoint, wid)
        first_version_id = pointer.model_version_id
        version = db.get(IntelligenceModelVersion, first_version_id)
        artifact = load_artifact(version)
        before = predict(db, wid, x)['probability']
        assert before > 0.5 and artifact['coefficients'] != [0.0] * len(x)
        # Fresh object-storage read, no in-process model cache; checksum validation is mandatory.
        assert load_artifact(version) == artifact
    assert learn_event(str(first_event)) == 'duplicate'
    with sync_session() as db:
        assert db.scalar(select(func.count()).select_from(IntelligenceModelVersion).where(
            IntelligenceModelVersion.workspace_id == wid)) == 1
    second_path = f'/v1/shoots/{shoot.id}/outputs/{pair[1].id}/feedback'
    assert (await client.put(second_path, headers=owner, json={'signals': ['dislike'], 'expected_redo_count': 0})).status_code == 200
    with sync_session() as db:
        second = db.scalar(select(GenerationFeedback).where(GenerationFeedback.output_id == pair[1].id))
    second_event = event_for(second)
    assert process_event(second_event) == 'processed'
    assert learn_event(str(second_event))['status'] == 'updated_shadow'
    with sync_session() as db:
        after = predict(db, wid, x)['probability']
        version_after = db.get(LearningCheckpoint, wid).model_version_id
        assert after < before
    from tests.conftest import admin_headers
    admin = await admin_headers(client)
    switch = (await client.get('/v1/admin/settings/self-learning', headers=admin)).json()
    assert (await client.patch('/v1/admin/settings/self-learning', headers=admin,
        json={'enabled': False, 'expected_revision': switch['revision']})).status_code == 200
    assert (await client.put(first_path, headers=owner,
        json={'signals': ['dislike'], 'expected_redo_count': 0})).status_code == 409
    assert learn_event(str(second_event)) == 'ineligible'
    with sync_session() as db:
        assert db.get(LearningCheckpoint, wid).model_version_id == version_after
    response = await client.post(f'/v1/admin/intelligence/models/{first_version_id}/rollback', headers=admin)
    assert response.status_code == 200, response.text
    assert response.json()['learning_paused'] is True
    with sync_session() as db:
        restored = predict(db, wid, x)['probability']
        assert restored == before
        from app.intelligence.events import capture_output
        shadow_event = capture_output(db, pair[1].id, 'generation_completed', event_key='synthetic-shadow-after-rollback')
    assert process_event(shadow_event) == 'processed'
    with sync_session() as db:
        event = db.get(GenerationLearningEvent, shadow_event)
        assert event.payload['shadow_prediction']['probability'] == before
        assert event.training_eligible is False
        assert db.get(LearningCheckpoint, wid).model_version_id == first_version_id
    evidence = {'synthetic_software_test': True, 'model': 'actual incremental logistic SGD',
                'initial_untrained_probability': 0.5, 'after_positive_label': before,
                'after_negative_label': after, 'restored_prediction': restored,
                'real_world_fashion_improvement': None, 'duplicate_did_not_create_version': True,
                'master_off_preserved_checkpoint': True, 'rollback_pauses_learning': True}
    (tmp_path / 'learning-cycle.json').write_text(json.dumps(evidence, indent=2))
    print('LEARNING_CYCLE_EVIDENCE=' + json.dumps(evidence, sort_keys=True))


async def test_concurrent_workers_and_label_correction_replay(client):
    _, wid = await workspace(client)
    with sync_session() as db:
        shoot, pair = add_pair(db, wid)
        rows = [runtime.record(db, shoot, pair[i], [signal]) for i, signal in enumerate(('like', 'dislike'))]
    events = [event_for(row) for row in rows]
    for event in events:
        assert process_event(event) == 'processed'
    with ThreadPoolExecutor(max_workers=2) as workers:
        results = list(workers.map(lambda eid: learn_event(str(eid)), events))
    assert sum(isinstance(r, dict) and r.get('status') == 'updated_shadow' for r in results) == 1
    with sync_session() as db:
        pointer = db.get(LearningCheckpoint, wid)
        first = db.get(IntelligenceModelVersion, pointer.model_version_id)
        assert first.example_count == 2
        corrected = runtime.record(db, shoot, pair[0], ['dislike'])
    correction = event_for(corrected)
    assert process_event(correction) == 'processed'
    assert learn_event(str(correction))['status'] == 'updated_shadow'
    with sync_session() as db:
        current = db.get(IntelligenceModelVersion, db.get(LearningCheckpoint, wid).model_version_id)
        assert current.example_count == 2 and current.metrics['replayed'] is True
        assert current.metrics['updates_this_run'] == 2


async def test_no_retroactive_enrollment_and_withdrawal_deletes_artifacts_when_disabled(client, monkeypatch):
    from app.core import storage
    from app.workers.intelligence import delete_model_artifacts
    _, wid = await workspace(client)
    with sync_session() as db:
        control = db.get(IntelligenceControl, 1)
        control.flags = {**control.flags, 'online_learning': False}
        shoot, pair = add_pair(db, wid)
        old = runtime.record(db, shoot, pair[0], ['like'])
    old_event = event_for(old)
    assert process_event(old_event) == 'processed'
    with sync_session() as db:
        control = db.get(IntelligenceControl, 1)
        control.flags = {**control.flags, 'online_learning': True}
    assert learn_event(str(old_event)) == 'INSUFFICIENT_VERIFIED_TRAINING_DATA'
    with sync_session() as db:
        new = runtime.record(db, shoot, pair[1], ['dislike'])
    new_event = event_for(new)
    assert process_event(new_event) == 'processed'
    assert learn_event(str(new_event))['examples'] == 1
    with sync_session() as db:
        version = db.get(IntelligenceModelVersion, db.get(LearningCheckpoint, wid).model_version_id)
        key = version.artifact_key
        assert storage.head(key) is not None
        monkeypatch.setattr(settings, 'intelligence_enabled', False)
        runtime.purge_workspace(db, wid)
    with sync_session() as db:
        assert db.get(LearningCheckpoint, wid) is None
        assert db.get(IntelligenceModelVersion, version.id) is None
        from sqlalchemy import text
        jobs = db.execute(text("SELECT payload FROM job_outbox WHERE workspace_id=:wid "
                               "AND job_type='intelligence.delete_model_artifacts'"), {'wid': wid}).scalars().all()
        assert jobs
    for job in jobs:
        delete_model_artifacts(**job)
    assert storage.head(key) is None


async def test_outbox_foreign_key_lock_does_not_block_serialized_model_updates(client):
    import uuid
    from sqlalchemy import text
    from app.workers import outbox
    _, wid = await workspace(client)
    def acquire_update_lock():
        with sync_session() as worker:
            worker.execute(text("SET LOCAL lock_timeout = '2s'"))
            assert runtime.context(worker, wid, lock=True) is not None
    with sync_session() as dispatcher:
        outbox.add(dispatcher, job_type='intelligence.process_event',
            kwargs={'event_id': str(uuid.uuid4())}, queue='intelligence',
            logical_key=f'test.fk-lock:{uuid.uuid4()}', workspace_id=wid)
        with ThreadPoolExecutor(max_workers=1) as workers:
            workers.submit(acquire_update_lock).result(timeout=5)


async def test_new_scheduled_training_control_and_human_approval_gate(client, monkeypatch):
    from sqlalchemy import select
    from app.db.models import LearningRun
    _, wid = await workspace(client)
    calls = []
    def evaluated(data):
        calls.append(data)
        return 'active', [0.1] * len(model.FEATURE_NAMES), {'synthetic_test': True}, 'synthetic evaluation'
    monkeypatch.setattr(model, 'evaluate', evaluated)
    with sync_session() as db:
        allowed = runtime.context(db, wid, lock=True)
        control = db.get(IntelligenceControl, 1)
        control.flags = {**control.flags, 'scheduled_training': False, 'human_approval_required': True}
        runtime.train_workspace(db, *allowed)
        assert calls == []
        control.flags = {**control.flags, 'scheduled_training': True}
        runtime.train_workspace(db, *allowed)
        db.flush()
        run = db.scalar(select(LearningRun).where(LearningRun.workspace_id == wid))
        assert len(calls) == 1 and run.status == 'shadow'
