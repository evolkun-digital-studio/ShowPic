"""Reviewed classifier labels obey the existing workspace training-consent boundary."""
import json
import uuid
from datetime import UTC, datetime

import pytest
from sqlalchemy import update

from app.core.config import settings
from app.db.models import LearningSettings, TrainingConsent, Workspace
from app.db.session import sync_session
from app.scripts.export_garment_classifications import export
from tests.conftest import admin_from_user, signup
from tests.test_garment_validation import create

pytestmark = pytest.mark.asyncio(loop_scope="session")


async def test_only_reviewed_labels_export_and_withdrawn_consent_stops_learning(client, tmp_path):
    headers = await signup(client, f"labels-{uuid.uuid4().hex}@example.com")
    me = (await client.get("/v1/auth/me", headers=headers)).json()
    workspace_id = uuid.UUID(me["workspace_id"])
    now = datetime.now(UTC)
    with sync_session() as db:
        db.execute(update(LearningSettings).where(LearningSettings.id == 1).values(enabled=True))
        ws = db.get(Workspace, workspace_id)
        ws.ml_consent, ws.ml_consent_at = True, now
        db.add(TrainingConsent(workspace_id=workspace_id, granted_at=now,
                               policy_version=settings.training_consent_policy_version))
    garment = await create(client, headers)
    proposed = await client.post(f"/v1/Apparels/{garment['id']}/classification-correction", headers=headers,
        json={"category": "non_garment", "subcategory": None, "problem": "incorrectly_accepted"})
    assert proposed.status_code == 202, proposed.text
    assert export(workspace_id, tmp_path / "unreviewed")["exported"] == 0
    admin = await admin_from_user(client, headers)
    reviewed = await client.post(f"/v1/admin/garment-classifications/{proposed.json()['id']}/review",
                                 headers=admin, json={"approved": True})
    assert reviewed.status_code == 200, reviewed.text
    # The proposal stays in the audit log as it was; it is decided once and leaves the review list
    again = await client.post(f"/v1/admin/garment-classifications/{proposed.json()['id']}/review", headers=admin, json={"approved": False})
    assert again.status_code == 404
    assert proposed.json()["id"] not in {r["id"] for r in (await client.get("/v1/admin/garment-classifications", headers=admin)).json()}
    assert export(workspace_id, tmp_path / "reviewed")["exported"] == 1
    rows = json.loads((tmp_path / "reviewed" / "manifest.json").read_text())
    assert rows[0]["category"] == "non_garment" and rows[0]["reviewed"] is True
    # Human labels are data for offline evaluation; they never rewrite live product verification.
    assert (await client.get(f"/v1/Apparels/{garment['id']}", headers=headers)).json()["status"] == "VERIFIED"
    with sync_session() as db:
        db.get(Workspace, workspace_id).ml_consent = False
    assert (await client.get("/v1/admin/garment-classifications", headers=admin)).json() == []
    with pytest.raises(ValueError, match="consent"):
        export(workspace_id, tmp_path / "withdrawn")
