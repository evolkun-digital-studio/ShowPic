"""QA_ALLOW_UNVERIFIED: the temporary testing override of the keep/download gate (app.quality.gate)."""

import uuid

import pytest

from app.contracts.quality import QAVerdict
from app.core.config import settings
from app.quality import gate
from tests.conftest import signup
from tests.test_credit_state import _consistent, _done_shoot, _states
from tests.test_qa_gate import _set_report, report

P, F, U = QAVerdict.PASS, QAVerdict.FAIL, QAVerdict.UNKNOWN
UNVERIFIED = report(("protected_pixels", P, True, ""), ("garment_collar", U, True, "not inspected"))
FAILED = report(("garment_collar", U, True, "not inspected"), ("garment_sleeve_length", F, True, "short"))


def _details(r) -> dict:
    return {"quality_report": r.to_dict()}


@pytest.mark.parametrize(
    "on,environment,details,accepted,unverified",
    [
        (False, "local", _details(UNVERIFIED), False, False),
        (True, "local", _details(UNVERIFIED), True, True),
        (True, "production", _details(UNVERIFIED), False, False),
        (True, "local", _details(FAILED), False, False),  # a measured failure is never waved through
        (True, "local", _details(report()), False, False),
        (True, "local", {"quality_report": "garbage"}, False, False),
        (True, "local", _details(report(("protected_pixels", P, True, ""))), True, False),
    ],
)
def test_override_rules(monkeypatch, on, environment, details, accepted, unverified):
    monkeypatch.setattr(settings, "qa_allow_unverified", on)
    monkeypatch.setattr(settings, "environment", environment)
    decision, only_override = gate.decide(details)
    assert (decision.accepted, only_override) == (accepted, unverified)


@pytest.mark.asyncio(loop_scope="session")
async def test_unverified_image_is_kept_free_and_failed_one_is_not(client, monkeypatch):
    h = await signup(client, f"qa-over-{uuid.uuid4().hex[:6]}@example.com")
    s = await _done_shoot(client, h, n=2)
    unsure, failed = (o["id"] for o in s["outputs"])
    _set_report(unsure, UNVERIFIED)
    _set_report(failed, FAILED)
    monkeypatch.setattr(settings, "qa_allow_unverified", True)
    url = f"/v1/shoots/{s['id']}/outputs"

    assert (await client.post(f"{url}/{failed}/keep", headers=h)).status_code == 409
    r = await client.post(f"{url}/{unsure}/keep", headers=h)
    assert r.status_code == 200 and r.json()["accepted"] is True, r.text
    assert (await client.post(f"{url}/{unsure}/keep", headers=h)).status_code == 200  # idempotent
    assert (await client.get("/v1/credits", headers=h)).json()["balance"] == 19  # its credit came back
    assert _states(s["id"])[0] == ("ready", "released")
    _consistent(s["id"])
    assert (await client.get(f"{url}/{unsure}/download", headers=h)).status_code == 200
    await client.post(f"/v1/shoots/{s['id']}/finalize", headers=h)
    assert (await client.get("/v1/credits", headers=h)).json()["balance"] == 20
    _consistent(s["id"])

    monkeypatch.setattr(settings, "qa_allow_unverified", False)
    assert (await client.get(f"{url}/{unsure}/download", headers=h)).status_code == 409  # blocked again
