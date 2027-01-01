"""Reported problems reach the next image as fixed instructions: real API, worker and database, mock provider."""

import uuid

import pytest
from sqlalchemy import select

from app.ai import imaging
from app.core.config import settings
from app.db.models import LearningSettings, Output, OutputAttempt
from app.db.session import sync_session
from app.learning import corrections
from app.locked import prompt as locked_prompt
from tests.conftest import signup
from tests.test_generation_speed import provider_spy  # noqa: F401 (fixture)
from tests.test_reference_locked import FULL_FRONT, _apparel, _locked_shoot


@pytest.fixture(autouse=True)
def learning_on(database, monkeypatch):
    # the real segmentation model has its own tests
    monkeypatch.setattr(imaging, "output_Apparel_mask", lambda img, category: (imaging.Apparel_mask(img), "cloth_seg"))
    monkeypatch.setattr(settings, "qa_retry_threshold", 0.0)  # one provider request per image
    switch(True)
    yield
    switch(False)


def switch(on):
    with sync_session() as db:
        row = db.get(LearningSettings, 1)
        row.enabled, row.revision = on, row.revision + 1


async def customer(client, consent=True):
    h = await signup(client, f"fix-{uuid.uuid4().hex[:8]}@example.com")
    if consent:
        assert (await client.patch("/v1/workspace/ml-consent", headers=h, json={"ml_consent": True})).status_code == 200
    return h


async def shoot(client, h, g):
    r = await _locked_shoot(client, h, g, FULL_FRONT)
    assert r.status_code == 201, r.text
    s = (await client.get(f"/v1/shoots/{r.json()['id']}", headers=h)).json()
    return s["id"], s["outputs"][0]["id"]


async def rate(client, h, ids, *signals, redo=0):
    r = await client.put(f"/v1/shoots/{ids[0]}/outputs/{ids[1]}/feedback", headers=h,
                         json={"signals": list(signals), "expected_redo_count": redo})  # fmt: skip
    assert r.status_code == 200, r.text


async def redo(client, h, ids, reason="other"):
    r = await client.post(f"/v1/shoots/{ids[0]}/outputs/{ids[1]}/redo", headers=h, json={"reason": reason})
    assert r.status_code == 200, r.text


def sent(spy):
    """Problems addressed in the latest provider request."""
    return [k for k, line in corrections.LINES.items() if line in spy[-1].prompt]


@pytest.mark.asyncio(loop_scope="session")
async def test_a_reported_problem_is_corrected_when_the_image_is_regenerated(client, provider_spy):  # noqa: F811
    h = await customer(client)
    ids = await shoot(client, h, await _apparel(client, h, "top"))
    standard = provider_spy[-1].prompt
    assert sent(provider_spy) == []
    await rate(client, h, ids, "dislike", "wrong_sleeves")
    await redo(client, h, ids, "colour")
    assert set(sent(provider_spy)) == {"wrong_sleeves", "wrong_colour"}
    assert provider_spy[-1].prompt.startswith(standard + "\n")  # nothing of the standard prompt changes
    with sync_session() as db:
        out = db.get(Output, uuid.UUID(ids[1]))
        assert out.generation_meta["corrections"] == ["wrong_colour", "wrong_sleeves"]
        attempt = db.scalar(select(OutputAttempt).where(OutputAttempt.output_id == out.id, OutputAttempt.outcome == "current"))
        assert attempt.prompt == provider_spy[-1].prompt


@pytest.mark.asyncio(loop_scope="session")
async def test_a_repeated_problem_is_corrected_in_new_shoots_until_it_is_withdrawn(client, provider_spy):  # noqa: F811
    h = await customer(client)
    top, trousers = await _apparel(client, h, "top"), await _apparel(client, h, "trousers")
    first = await shoot(client, h, top)
    await rate(client, h, first, "dislike", "incorrect_fit")
    second = await shoot(client, h, top)
    assert sent(provider_spy) == []  # one report is not a pattern
    await rate(client, h, second, "dislike", "incorrect_fit")
    await shoot(client, h, top)
    assert sent(provider_spy) == ["incorrect_fit"]
    await shoot(client, h, trousers)
    assert sent(provider_spy) == []  # another garment type
    other = await customer(client)
    await shoot(client, other, await _apparel(client, other, "top"))
    assert sent(provider_spy) == []  # another customer
    await rate(client, h, second)  # taken back
    await shoot(client, h, top)
    assert sent(provider_spy) == []


@pytest.mark.asyncio(loop_scope="session")
async def test_off_or_no_consent_sends_the_standard_prompt(client, provider_spy, monkeypatch):  # noqa: F811
    h = await customer(client)
    ids = await shoot(client, h, await _apparel(client, h, "top"))
    standard = provider_spy[-1].prompt
    await rate(client, h, ids, "dislike", "wrong_colour")
    switch(False)
    await redo(client, h, ids, "colour")
    assert provider_spy[-1].prompt == standard
    switch(True)
    with monkeypatch.context() as m:
        m.setattr(corrections, "build", lambda *a, **k: 1 / 0)
        fallback = corrections.apply("x", workspace_id=uuid.UUID(int=0), output_id=uuid.UUID(ids[1]), category="top")
        assert (fallback.prompt, fallback.problems) == ("x", [])
    assert (await client.patch("/v1/workspace/ml-consent", headers=h, json={"ml_consent": False})).status_code == 200
    path = f"/v1/shoots/{ids[0]}/outputs/{ids[1]}/feedback"
    assert (await client.get(path, headers=h)).json() == {"available": False, "needs_consent": True, "signals": []}
    await redo(client, h, ids, "colour")
    assert provider_spy[-1].prompt == standard
    switch(False)
    assert (await client.get(path, headers=h)).json()["needs_consent"] is False


def test_the_lines_say_nothing_about_the_person():
    for line in corrections.LINES.values():
        low = line.lower()
        assert [w for w in locked_prompt.forbidden_terms() if w in low] == []
        assert not any(w in low for w in ("muscle", "slim", "build", "face", "skin", "{"))
