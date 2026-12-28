"""Shared QAVerdict contract (PROPOSED, Phase 0C): a mandatory FAIL or UNKNOWN can't be kept, charged or
downloaded as an accepted image."""

import json
import uuid

import pytest
from sqlalchemy import text

from app.contracts.quality import QAVerdict, QualityCheck, QualityReport, gate_for_output
from app.db.session import sync_session
from app.core.config import settings
from tests.conftest import signup
from tests.test_credit_state import _consistent, _done_shoot, _states

pytestmark = pytest.mark.asyncio(loop_scope="session")

P, F, U, NA = QAVerdict.PASS, QAVerdict.FAIL, QAVerdict.UNKNOWN, QAVerdict.NOT_APPLICABLE


def report(*checks) -> QualityReport:
    return QualityReport(tuple(QualityCheck(n, v, m, r) for n, v, m, r in checks))


@pytest.mark.parametrize(
    ("checks", "accepted"),
    [
        ([("protected_pixels", P, True, ""), ("colour", P, True, "")], True),
        ([("protected_pixels", P, True, ""), ("colour", F, True, "dE 9.1")], False),
        ([("protected_pixels", P, True, ""), ("logo_text", U, True, "text occluded")], False),
        ([("protected_pixels", P, True, ""), ("logo_text", NA, True, "garment has no visible text")], True),
        ([("protected_pixels", P, True, ""), ("logo_text", NA, True, "")], False),  # N/A without a reason
        ([("protected_pixels", P, True, ""), ("grain", F, False, "noisy")], True),  # optional never blocks
        ([("grain", P, False, "")], False),  # no mandatory check recorded = UNKNOWN
        ([], False),
    ],
)
def test_acceptance_rules(checks, accepted):
    assert report(*checks).acceptance().accepted is accepted


def test_round_trip_and_strict_parsing():
    r = report(("protected_pixels", P, True, ""), ("colour", F, True, "dE 9.1"))
    again = QualityReport.from_dict(json.loads(json.dumps(r.to_dict())))
    assert again.acceptance() == r.acceptance()
    weird = {"checks": [{"name": "colour", "verdict": "MAYBE"}]}  # unknown verdict, mandatory flag missing
    assert QualityReport.from_dict(weird).acceptance().accepted is False
    assert gate_for_output({"quality_report": "garbage"}).accepted is False
    assert gate_for_output({}).accepted is True  # legacy path: decision pending at the 0C gate


def _set_report(output_id, r: QualityReport) -> None:
    with sync_session() as db:
        db.execute(
            text(
                "UPDATE outputs SET qa_details = qa_details || "
                "jsonb_build_object('quality_report', CAST(:r AS jsonb)) WHERE id=:id"
            ),
            {"id": output_id, "r": json.dumps(r.to_dict())},
        )


async def test_blocked_image_is_not_kept_or_charged(client, monkeypatch):
    # The gate's default contract: a mandatory UNKNOWN blocks keep. QA_ALLOW_UNVERIFIED is a local testing
    # override (app.modules.shoots.router.acceptance) and must not decide what this test sees.
    monkeypatch.setattr(settings, "qa_allow_unverified", False)
    h = await signup(client, f"qa-block-{uuid.uuid4().hex[:6]}@example.com")
    s = await _done_shoot(client, h, n=2)
    bad, good = s["outputs"][0]["id"], s["outputs"][1]["id"]
    _set_report(bad, report(("protected_pixels", P, True, ""), ("logo_text", U, True, "logo not readable")))
    _set_report(good, report(("protected_pixels", P, True, ""), ("colour", P, True, "")))

    r = await client.post(f"/v1/shoots/{s['id']}/outputs/{bad}/keep", headers=h)
    assert r.status_code == 409 and r.json()["error"]["code"] == "qa_blocked"
    assert r.json()["error"]["details"]["checks"] == ["logo_text"]
    assert (await client.get("/v1/credits", headers=h)).json()["balance"] == 18  # nothing captured
    assert _states(s["id"])[0] == ("ready", "held")

    r = await client.post(f"/v1/shoots/{s['id']}/outputs/{good}/keep", headers=h)
    assert r.status_code == 200
    await client.post(f"/v1/shoots/{s['id']}/finalize", headers=h)
    assert (await client.get("/v1/credits", headers=h)).json()["balance"] == 19  # charged only the accepted one
    _consistent(s["id"])


async def test_kept_image_that_later_fails_cannot_be_downloaded(client):
    h = await signup(client, f"qa-dl-{uuid.uuid4().hex[:6]}@example.com")
    s = await _done_shoot(client, h, n=1)
    oid = s["outputs"][0]["id"]
    assert (await client.post(f"/v1/shoots/{s['id']}/outputs/{oid}/keep", headers=h)).status_code == 200
    _set_report(oid, report(("protected_pixels", F, True, "312 protected pixels changed")))
    r = await client.get(f"/v1/shoots/{s['id']}/outputs/{oid}/download", headers=h)
    assert r.status_code == 409 and r.json()["error"]["code"] == "qa_blocked"
    r = await client.post(f"/v1/shoots/{s['id']}/download-zip", headers=h)
    assert r.status_code == 409 and r.json()["error"]["code"] == "qa_blocked"
