"""Operational event contracts; synthetic values are not model accuracy evidence."""
from app.intelligence.events import bounded_facts, default_flags
import pytest


def test_payload_excludes_untrusted_text_and_secrets():
    assert bounded_facts({'model': 'model-v1', 'prompt': 'secret', 'api_key': 'secret',
                          'comment': 'personal text', 'timings': {'total_ms': 123}}) == {
        'model': 'model-v1', 'timings': {'total_ms': 123}}


def test_unvalidated_automation_is_off():
    flags = default_flags()
    assert flags['event_collection'] is True
    assert flags['online_learning'] is False
    assert flags['automatic_deployment'] is False


def test_capture_is_idempotent_and_processing_keeps_unknown_quality(database, monkeypatch):
    import uuid
    from sqlalchemy import select, text
    from app.core.config import settings
    from app.db.models import Workspace, Shoot, Output, Preset
    from app.db.session import sync_session
    from app.intelligence.events import capture_output, process_event
    from app.intelligence.models import GenerationLearningEvent, GenerationQualityScore
    monkeypatch.setattr(settings, 'intelligence_enabled', True)
    with sync_session() as db:
        ws = Workspace(name='Event integration fixture')
        db.add(ws)
        db.flush()
        shoot = Shoot(workspace_id=ws.id, preset_id=db.scalar(select(Preset.id).limit(1)),
                      num_images=1, idempotency_key=uuid.uuid4().hex, preset_snapshot={})
        db.add(shoot)
        db.flush()
        out = Output(workspace_id=ws.id, shoot_id=shoot.id, position=0, status='needs_review',
                     qa_details={'quality_report': {'checks': [{'name': 'logo', 'verdict': 'UNKNOWN'}]}})
        db.add(out)
        db.flush()
        event_id = capture_output(db, out.id, 'generated')
        assert event_id is not None
        assert capture_output(db, out.id, 'generated') == event_id
        assert db.scalar(text("SELECT count(*) FROM job_outbox WHERE payload->>'event_id'=:id"),
                         {'id': str(event_id)}) == 1
    assert process_event(event_id) == 'processed'
    assert process_event(event_id) == 'skipped'
    with sync_session() as db:
        row = db.get(GenerationLearningEvent, event_id)
        assert row.training_eligible is False
        assert row.attempts == 1
        assert db.get(GenerationQualityScore, event_id).measurements['checks'][0]['verdict'] == 'UNKNOWN'


def test_failed_event_insert_does_not_rollback_customer_change(database, monkeypatch):
    import uuid
    from sqlalchemy import select
    from app.core.config import settings
    from app.db.models import Workspace, Shoot, Output, Preset
    from app.db.session import sync_session
    from app.intelligence.events import capture_output
    from app.workers import outbox
    monkeypatch.setattr(settings, 'intelligence_enabled', True)
    def unavailable(*args, **kwargs):
        raise RuntimeError('Synthetic event enqueue failure')
    monkeypatch.setattr(outbox, 'add', unavailable)
    with sync_session() as db:
        ws = Workspace(name='business change committed')
        db.add(ws)
        db.flush()
        ws_id = ws.id
        shoot = Shoot(workspace_id=ws.id, preset_id=db.scalar(select(Preset.id).limit(1)),
                      num_images=1, idempotency_key=uuid.uuid4().hex, preset_snapshot={})
        db.add(shoot)
        db.flush()
        out = Output(workspace_id=ws.id, shoot_id=shoot.id, position=0, status='ready')
        db.add(out)
        db.flush()
        assert capture_output(db, out.id, 'generated') is None
    with sync_session() as db:
        assert db.get(Workspace, ws_id).name == 'business change committed'


@pytest.mark.parametrize('change', ['enable_after_capture', 'renew_consent'])
def test_pending_events_never_enroll_across_consent_epochs(database, monkeypatch, change):
    import uuid
    from datetime import UTC, datetime, timedelta
    from sqlalchemy import select
    from app.core.config import settings
    from app.db.models import Workspace, Shoot, Output, Preset, LearningSettings
    from app.db.session import sync_session
    from app.intelligence.events import capture_output, process_event
    from app.intelligence.models import GenerationLearningEvent
    monkeypatch.setattr(settings, 'intelligence_enabled', True)
    with sync_session() as db:
        switch = db.get(LearningSettings, 1)
        switch.enabled = change == 'renew_consent'
        ws = Workspace(name='Epoch fixture', ml_consent=True,
            ml_consent_at=datetime.now(UTC) - timedelta(hours=1),
            consent_policy_version=settings.ml_consent_policy_version)
        db.add(ws)
        db.flush()
        shoot = Shoot(workspace_id=ws.id, preset_id=db.scalar(select(Preset.id).limit(1)),
                      num_images=1, idempotency_key=uuid.uuid4().hex, preset_snapshot={})
        db.add(shoot)
        db.flush()
        out = Output(workspace_id=ws.id, shoot_id=shoot.id, position=0, status='ready')
        db.add(out)
        db.flush()
        event_id = capture_output(db, out.id, 'generated')
        assert event_id
        if change == 'enable_after_capture':
            switch.enabled, switch.revision = True, switch.revision + 1
        else:
            assert db.get(GenerationLearningEvent, event_id).payload['training_allowed_at_capture'] is True
            ws.ml_consent_at = datetime.now(UTC)
    assert process_event(event_id) == 'processed'
    with sync_session() as db:
        assert db.get(GenerationLearningEvent, event_id).training_eligible is False


def test_reconciliation_restores_missing_terminal_events_without_training(database, monkeypatch):
    from sqlalchemy import select
    from app.core.config import settings
    from app.db.models import Workspace
    from app.db.session import sync_session
    from app.intelligence.events import recover_events, process_event
    from app.intelligence.models import GenerationLearningEvent
    from tests.test_learning_runtime import add_pair
    monkeypatch.setattr(settings, 'intelligence_enabled', True)
    with sync_session() as db:
        ws = Workspace(name='Recovery fixture')
        db.add(ws)
        db.flush()
        ws_id = ws.id
        add_pair(db, ws_id)
    assert recover_events() >= 2
    with sync_session() as db:
        rows = db.scalars(select(GenerationLearningEvent).where(
            GenerationLearningEvent.workspace_id == ws_id)).all()
        assert len(rows) == 2
        ids = [row.id for row in rows]
        assert all(row.payload['reconciled'] and not row.payload['training_allowed_at_capture'] for row in rows)
    recover_events()
    for event_id in ids:
        assert process_event(event_id) == 'processed'
    with sync_session() as db:
        rows = db.scalars(select(GenerationLearningEvent).where(
            GenerationLearningEvent.workspace_id == ws_id)).all()
        assert len(rows) == 2
        assert all(not row.training_eligible for row in rows)
