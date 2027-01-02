"""Queued jobs recheck consent and redact external text. Real local DB; no paid calls."""
import json
from datetime import UTC, datetime, timedelta

import pytest

from app.core.config import settings
from app.db.models import CorrectionOutcome, GenerationFeedback, LearningRun, LearningSettings, OutputAttempt, Workspace
from app.db.session import sync_session
from app.learning import interpret, model, outcomes, runtime
from tests.test_learning_runtime import add_pair, learning_switch, workspace  # noqa: F401

pytestmark = pytest.mark.asyncio(loop_scope="session")


async def sample(client):
    _, wid = await workspace(client)
    with sync_session() as db:
        shoot, pair = add_pair(db, wid)
        row = runtime.record(db, shoot, pair[0], [], comment="logo is blurry")
        return wid, row.id, shoot, pair[0]


@pytest.mark.parametrize("change", ["off", "withdraw", "renew"])
async def test_queued_comment_rechecks_current_eligibility(client, monkeypatch, change):
    wid, fid, _, _ = await sample(client)
    with sync_session() as db:
        if change == "off": db.get(LearningSettings, 1).enabled = False
        elif change == "withdraw": db.get(Workspace, wid).ml_consent = False
        else: db.get(Workspace, wid).ml_consent_at = datetime.now(UTC) + timedelta(seconds=1)
    calls = []
    monkeypatch.setattr(interpret, "interpret", lambda *a, **k: calls.append(a) or {})
    assert interpret.process(fid) == "skipped"
    assert calls == []


async def test_comment_result_cannot_persist_after_learning_switched_off(client, monkeypatch):
    _, fid, _, _ = await sample(client)
    def external(*args, **kwargs):
        with sync_session() as db: db.get(LearningSettings, 1).enabled = False
        return {"issues": [], "protected": []}
    monkeypatch.setattr(interpret, "interpret", external)
    assert interpret.process(fid) == "skipped"
    with sync_session() as db: assert db.get(GenerationFeedback, fid).corrections_status == "pending"


async def test_external_interpreter_receives_redacted_contact_details(monkeypatch):
    from app.ai.providers import openai_provider
    captured = []
    monkeypatch.setattr(settings, "openai_api_key", "fake-not-sent")
    monkeypatch.setattr(settings, "feedback_model", "fake-interpreter")
    monkeypatch.setattr(interpret, "_over_budget", lambda: False)
    def provider(**kwargs):
        captured.append(json.loads(kwargs["content"])["feedback"])
        return {"issues": [], "protected": []}, None
    monkeypatch.setattr(openai_provider, "structured", provider)
    interpret.interpret("Email me at customer@example.com or +91 98765 43210; logo is blurry", [])
    assert captured and "customer@example.com" not in captured[0]
    assert "98765" not in captured[0] and "logo is blurry" in captured[0]


async def test_redo_is_unlabelled(client):
    _, wid = await workspace(client)
    with sync_session() as db:
        shoot, pair = add_pair(db, wid)
        assert runtime.record_implicit(db, shoot, pair[0], "redo").label is None


async def test_retired_checkpoint_is_retained(client):
    _, wid = await workspace(client)
    with sync_session() as db:
        run = LearningRun(workspace_id=wid, settings_revision=1, dataset_hash="fixture", status="active",
                          feature_version=model.FEATURE_VERSION, coefficients=[0.25] * len(model.FEATURE_NAMES),
                          feedback_ids=[], metrics={}, reason="synthetic checkpoint")
        db.add(run); db.flush()
        runtime.retire_models(db, wid)
        db.refresh(run)
        assert run.status == "retired" and run.coefficients == [0.25] * len(model.FEATURE_NAMES)


async def test_vision_result_rechecks_switch_before_persistence(client, monkeypatch):
    wid, fid, shoot, output = await sample(client)
    with sync_session() as db:
        before = OutputAttempt(output_id=output.id, attempt_no=1, image_key="before.png")
        after = OutputAttempt(output_id=output.id, attempt_no=2, image_key="after.png")
        db.add_all([before, after]); db.flush()
        row = CorrectionOutcome(workspace_id=wid, output_id=output.id, feedback_id=fid,
            before_attempt_id=before.id, after_attempt_id=after.id, issues=[],
            checks={name: {"verdict": "unknown"} for name in outcomes.JUDGED})
        db.add(row); db.flush(); oid = row.id
    from app.ai.providers import openai_provider
    from app.workers import pipeline
    monkeypatch.setattr(settings, "openai_api_key", "fake-not-sent")
    monkeypatch.setattr(settings, "feedback_judge_model", "fake-judge")
    monkeypatch.setattr(pipeline, "_spend_today", lambda db: 0)
    monkeypatch.setattr(outcomes.storage, "get_bytes", lambda key: b"fake-image")
    monkeypatch.setattr(outcomes, "_side", lambda raw: raw)
    def external(**kwargs):
        with sync_session() as db: db.get(LearningSettings, 1).enabled = False
        return {name: "B" for name in outcomes.JUDGED}, None
    monkeypatch.setattr(openai_provider, "structured", external)
    assert outcomes.judge(oid) == "skipped"
    with sync_session() as db:
        assert all(c["verdict"] == "unknown" for c in db.get(CorrectionOutcome, oid).checks.values())


async def test_withdrawal_invalidates_new_event_eligibility_and_keeps_operational_record(client, monkeypatch):
    from app.intelligence.models import GenerationLearningEvent
    monkeypatch.setattr(settings, "intelligence_enabled", True)
    _, wid = await workspace(client)
    with sync_session() as db:
        row = GenerationLearningEvent(workspace_id=wid, event_key="withdrawal-example", event_type="feedback",
                                      payload={}, training_eligible=True, status="processed")
        db.add(row); db.flush(); event_id = row.id
        runtime.purge_workspace(db, wid)
    with sync_session() as db:
        row = db.get(GenerationLearningEvent, event_id)
        assert row is not None and row.training_eligible is False


async def test_optional_event_hook_failure_does_not_lose_feedback(client, monkeypatch):
    from app.intelligence import events
    monkeypatch.setattr(settings, "intelligence_enabled", True)
    def failed(*args): raise RuntimeError("event service unavailable")
    monkeypatch.setattr(events, "capture_feedback", failed)
    _, fid, _, _ = await sample(client)
    with sync_session() as db:
        assert db.get(GenerationFeedback, fid).comment == "logo is blurry"


@pytest.mark.parametrize("check", ["dataset", "serving"])
async def test_historical_negative_redo_cannot_train_or_serve(client, check):
    _, wid = await workspace(client)
    with sync_session() as db:
        shoot, pair = add_pair(db, wid)
        row = runtime.record_implicit(db, shoot, pair[0], "redo")
        row.label = False  # A persisted record from before the semantic label correction.
        switch = db.get(LearningSettings, 1)
        switch.worker_revision, switch.worker_heartbeat_at = switch.revision, datetime.now(UTC)
        db.add(LearningRun(workspace_id=wid, settings_revision=switch.revision, dataset_hash="legacy-redo",
            status="active", feature_version=model.FEATURE_VERSION, coefficients=[0.25] * len(model.FEATURE_NAMES),
            feedback_ids=[str(row.id)], metrics={}, reason="old model trained on an ambiguous redo"))
        db.flush()
        if check == "dataset": assert runtime.examples_for(db, db.get(Workspace, wid)) == []
        else: assert runtime.learned_best(db, wid, pair) is None
