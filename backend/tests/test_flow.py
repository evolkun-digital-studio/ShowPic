"""End-to-end: sign up -> upload -> Apparel analysis -> confirm -> shoot -> QA -> keep/redo -> finalise."""

import uuid

import pytest

from tests.conftest import Apparel_photo, signup, upload

pytestmark = pytest.mark.asyncio(loop_scope="session")


async def ready_Apparel(client, headers) -> dict:
    key = await upload(client, headers, Apparel_photo())
    r = await client.post(
        "/v1/Apparels", headers=headers, json={"name": "Navy stripe shirt", "category": "shirt", "source_keys": [key]}
    )
    assert r.status_code == 201, r.text
    g = (await client.get(f"/v1/Apparels/{r.json()['id']}", headers=headers)).json()
    assert g["status"] == "ready", g
    return g


async def test_full_shoot_flow(client):
    h = await signup(client, f"flow-{uuid.uuid4().hex[:6]}@example.com")
    g = await ready_Apparel(client, h)
    assert g["Apparel_json"]["colours"], "dominant colours were read"
    assert g["input_quality"]["ok"]

    r = await client.post(
        f"/v1/Apparels/{g['id']}/confirm",
        headers=h,
        json={"colour_names": ["navy"], "pattern": "stripes", "must_keep": ["white chest stripe"]},
    )
    assert r.json()["confirmed"] is True

    presets = (await client.get("/v1/presets", headers=h)).json()
    studio = next(p for p in presets if p["slug"] == "studio-white")

    body = {"Apparel_id": g["id"], "preset_id": studio["id"], "num_images": 4}
    idem = {**h, "Idempotency-Key": "test-shoot-0001"}
    r = await client.post("/v1/shoots", headers=idem, json=body)
    assert r.status_code == 201, r.text
    shoot = (await client.get(f"/v1/shoots/{r.json()['id']}", headers=h)).json()
    assert shoot["status"] == "done", shoot
    assert len(shoot["outputs"]) == 4
    assert all(o["status"] in ("ready", "needs_review") for o in shoot["outputs"])  # QA alone never fails an image
    assert all(o["qa_score"] is not None for o in shoot["outputs"])

    # Replaying the same Idempotency-Key returns the same shoot and does not hold credits twice
    again = await client.post("/v1/shoots", headers=idem, json=body)
    assert again.json()["id"] == shoot["id"]
    credits = (await client.get("/v1/credits", headers=h)).json()
    assert credits["balance"] == 16  # 20 signup - 4 held

    usable = [o for o in shoot["outputs"] if o["status"] in ("ready", "needs_review")]
    keep = usable[0]
    r = await client.post(f"/v1/shoots/{shoot['id']}/outputs/{keep['id']}/keep", headers=h)
    assert r.status_code == 200 and r.json()["kept"]
    r = await client.post(f"/v1/shoots/{shoot['id']}/outputs/{keep['id']}/keep", headers=h)  # idempotent
    assert r.status_code == 200

    redo = shoot["outputs"][-1] if shoot["outputs"][-1]["id"] != keep["id"] else shoot["outputs"][-2]
    r = await client.post(f"/v1/shoots/{shoot['id']}/outputs/{redo['id']}/redo", headers=h, json={"reason": "colour"})
    assert r.status_code == 200, r.text
    after = (await client.get(f"/v1/shoots/{shoot['id']}", headers=h)).json()
    redone = next(o for o in after["outputs"] if o["id"] == redo["id"])
    assert redone["redo_count"] == 1 and redone["status"] in ("ready", "needs_review")

    r = await client.post(f"/v1/shoots/{shoot['id']}/finalize", headers=h)
    assert r.json()["finalized"]
    credits = (await client.get("/v1/credits", headers=h)).json()
    assert credits["balance"] == 19  # charged exactly one kept image

    metrics = (await client.get("/v1/admin/metrics", headers=h)).json()
    assert metrics["images_kept"] == 1 and metrics["redo_reasons"] == {"colour": 1}


async def test_insufficient_credits_returns_402(client):
    h = await signup(client, f"poor-{uuid.uuid4().hex[:6]}@example.com")
    g = await ready_Apparel(client, h)
    street = next(p for p in (await client.get("/v1/presets", headers=h)).json() if p["slug"] == "street-lifestyle")
    for i in range(3):  # 2 credits x 4 images = 8 each; 20 credits allows two
        r = await client.post(
            "/v1/shoots",
            headers={**h, "Idempotency-Key": f"poor-shoot-{i:04d}"},
            json={"Apparel_id": g["id"], "preset_id": street["id"], "num_images": 4},
        )
        if i < 2:
            assert r.status_code == 201, r.text
        else:
            assert r.status_code == 402
            assert r.json()["error"]["code"] == "insufficient_credits"


async def test_workspace_isolation(client):
    a = await signup(client, f"a-{uuid.uuid4().hex[:6]}@example.com")
    b = await signup(client, f"b-{uuid.uuid4().hex[:6]}@example.com")
    g = await ready_Apparel(client, a)
    r = await client.get(f"/v1/Apparels/{g['id']}", headers=b)
    assert r.status_code == 404
    # B cannot register A's upload key
    key = await upload(client, a, Apparel_photo())
    r = await client.post("/v1/Apparels", headers=b, json={"name": "x", "source_keys": [key]})
    assert r.status_code == 403


async def test_blurry_upload_rejected(client):
    h = await signup(client, f"blur-{uuid.uuid4().hex[:6]}@example.com")
    key = await upload(client, h, Apparel_photo(size=(300, 400)))  # under the hard minimum (400 px)
    r = await client.post("/v1/Apparels", headers=h, json={"name": "tiny", "source_keys": [key]})
    g = (await client.get(f"/v1/Apparels/{r.json()['id']}", headers=h)).json()
    assert g["status"] == "rejected" and "too_small" in g["input_quality"]["issues"]
    assert not g["input_quality"]["ok"]

    # Still rejected on re-check; only rejected Apparels may be re-analysed
    r = await client.post(f"/v1/Apparels/{g['id']}/reanalyse", headers=h)
    assert r.status_code == 200, r.text
    g = (await client.get(f"/v1/Apparels/{g['id']}", headers=h)).json()
    assert g["status"] == "rejected"


async def test_borderline_upload_accepted_with_warning(client):
    h = await signup(client, f"warn-{uuid.uuid4().hex[:6]}@example.com")
    key = await upload(client, h, Apparel_photo(size=(600, 800)))  # between hard (400) and warn (768)
    r = await client.post("/v1/Apparels", headers=h, json={"name": "phone shot", "source_keys": [key]})
    g = (await client.get(f"/v1/Apparels/{r.json()['id']}", headers=h)).json()
    assert g["status"] == "ready", g
    assert g["input_quality"]["ok"] and not g["input_quality"]["issues"]
    assert "low_resolution" in g["input_quality"]["warnings"]

    r = await client.post(f"/v1/Apparels/{g['id']}/reanalyse", headers=h)
    assert r.status_code == 409  # not rejected


async def test_qa_catches_colour_error():
    """The mock provider shifts hue on every 5th seed; QA must score that well below a faithful image."""
    from app.ai import imaging, qa
    from app.ai.providers.base import GenerationRequest
    from app.ai.providers.mock import MockProvider

    photo = imaging.reencode(Apparel_photo())[0]
    img = imaging.load(photo)
    gjson = {"colours": imaging.dominant_colours(img)}
    sig = imaging.ab_signature(img)
    good = MockProvider().generate(GenerationRequest(prompt="", Apparel_png=photo, nonce=7))
    bad = MockProvider().generate(GenerationRequest(prompt="", Apparel_png=photo, nonce=10))
    good_s = qa.score(gjson, sig, imaging.load(good.image_png))["score"]
    bad_s = qa.score(gjson, sig, imaging.load(bad.image_png))["score"]
    assert good_s > 0.8 and bad_s < good_s - 0.2, (good_s, bad_s)


async def test_output_cost_includes_every_qa_attempt(client, monkeypatch):
    """QA retries are separately billed, so output cost must match the sum of successful provider calls."""
    from decimal import Decimal
    from unittest import mock

    from sqlalchemy import func, select

    from app.ai import imaging
    from app.ai.providers.base import GenerationResult
    from app.db.models import Output, ProviderCall
    from app.db.session import sync_session
    from app.workers import pipeline

    h = await signup(client, f"cost-{uuid.uuid4().hex[:6]}@example.com")
    g = await ready_Apparel(client, h)
    studio = next(p for p in (await client.get("/v1/presets", headers=h)).json() if p["slug"] == "studio-white")
    with mock.patch("app.workers.outbox.nudge"):
        r = await client.post(
            "/v1/shoots",
            headers={**h, "Idempotency-Key": f"cost-{uuid.uuid4()}"},
            json={"Apparel_id": g["id"], "preset_id": studio["id"], "num_images": 1},
        )
    assert r.status_code == 201, r.text
    sid = uuid.UUID(r.json()["id"])
    oid = uuid.UUID(r.json()["outputs"][0]["id"])

    class CostProvider:
        name = "cost-test"

        def __init__(self):
            self.costs = iter((0.12, 0.34))

        def generate(self, req):
            return GenerationResult(
                image_png=imaging.reencode(Apparel_photo())[0],
                provider=self.name,
                model=req.model,
                cost_usd=next(self.costs),
            )

    provider = CostProvider()
    reports = iter(({"score": 0.70}, {"score": 0.90}))
    monkeypatch.setattr(pipeline, "route", lambda _: [(provider, "cost-model")])
    monkeypatch.setattr(pipeline.qa, "score", lambda *args, **kwargs: next(reports))
    with sync_session() as db:
        assert pipeline.claim_output(db, oid)

    assert pipeline.generate_output(sid, oid) == "ready"

    with sync_session() as db:
        output_cost = db.scalar(select(Output.cost_usd).where(Output.id == oid))
        provider_cost = db.scalar(
            select(func.sum(ProviderCall.cost_usd)).where(ProviderCall.shoot_id == sid, ProviderCall.success.is_(True))
        )
    assert output_cost == provider_cost == Decimal("0.46000")


async def test_sweeper_recovers_stuck_shoot_without_losing_credits(client):
    """A worker died mid-shoot (stale shoot heartbeat, expired output leases): the sweeper reclaims every output and
    re-runs the shoot to completion. No credit is lost; nothing is charged until an image is kept."""
    from unittest import mock

    from sqlalchemy import text

    from app.db.session import sync_session
    from app.workers.tasks import sweep

    h = await signup(client, f"stuck-{uuid.uuid4().hex[:6]}@example.com")
    g = await ready_Apparel(client, h)
    studio = next(p for p in (await client.get("/v1/presets", headers=h)).json() if p["slug"] == "studio-white")
    with mock.patch("app.workers.outbox.nudge"):  # committed, never published: as if the worker took it and died
        r = await client.post(
            "/v1/shoots",
            headers={**h, "Idempotency-Key": f"stuck-shoot-{uuid.uuid4()}"},
            json={"Apparel_id": g["id"], "preset_id": studio["id"], "num_images": 3},
        )
    sid = r.json()["id"]
    assert (await client.get("/v1/credits", headers=h)).json()["balance"] == 17
    with sync_session() as db:
        db.execute(text("UPDATE job_outbox SET published_at = now() WHERE payload->>'shoot_id' = :id"), {"id": sid})
        db.execute(
            text("UPDATE shoots SET status='processing', heartbeat_at = now() - interval '1 hour' WHERE id=:id"),
            {"id": sid},
        )
        db.execute(
            text(
                "UPDATE outputs SET status='generating', claim_owner=gen_random_uuid(), "
                "lease_expires_at = now() - interval '1 minute', updated_at = now() - interval '1 hour' "
                "WHERE shoot_id=:id"
            ),
            {"id": sid},
        )
    summary = sweep()
    assert summary["reclaimed_outputs"] >= 3 and summary["stuck_shoots"] >= 1
    s = (await client.get(f"/v1/shoots/{sid}", headers=h)).json()
    assert s["status"] == "done" and not s["finalized"]
    assert all(o["status"] in ("ready", "needs_review") for o in s["outputs"])
    assert (await client.get("/v1/credits", headers=h)).json()["balance"] == 17  # still held, none charged
    await client.post(f"/v1/shoots/{sid}/finalize", headers=h)
    assert (await client.get("/v1/credits", headers=h)).json()["balance"] == 20


async def test_sweeper_does_not_touch_healthy_inflight_output(client):
    """An old output timestamp is not evidence of failure while its lease is live."""
    from unittest import mock

    from sqlalchemy import text

    from app.db.session import sync_session
    from app.workers.tasks import sweep

    h = await signup(client, f"healthy-{uuid.uuid4().hex[:6]}@example.com")
    g = await ready_Apparel(client, h)
    studio = next(p for p in (await client.get("/v1/presets", headers=h)).json() if p["slug"] == "studio-white")
    with mock.patch("app.workers.outbox.nudge"):
        r = await client.post(
            "/v1/shoots",
            headers={**h, "Idempotency-Key": f"healthy-{uuid.uuid4()}"},
            json={"Apparel_id": g["id"], "preset_id": studio["id"], "num_images": 1},
        )
    assert r.status_code == 201, r.text
    sid = uuid.UUID(r.json()["id"])
    oid = uuid.UUID(r.json()["outputs"][0]["id"])
    with sync_session() as db:
        db.execute(
            text("UPDATE job_outbox SET published_at = now() WHERE payload->>'shoot_id' = :id"), {"id": str(sid)}
        )
        db.execute(
            text("UPDATE shoots SET status='processing', heartbeat_at=now(), updated_at=now() WHERE id=:id"),
            {"id": sid},
        )
        db.execute(
            text(
                "UPDATE outputs SET status='generating', claim_owner=gen_random_uuid(), "
                "lease_expires_at = now() + interval '1 minute', updated_at=now() - interval '2 hours' WHERE id=:id"
            ),
            {"id": oid},
        )

    sweep()

    with sync_session() as db:
        assert db.execute(text("SELECT status FROM outputs WHERE id=:id"), {"id": oid}).scalar_one() == "generating"
        db.execute(text("UPDATE outputs SET status='failed', credit_state='released' WHERE id=:id"), {"id": oid})
    assert (await client.get("/v1/credits", headers=h)).json()["balance"] == 19


async def test_sweeper_reclaims_orphaned_output_under_done_shoot_once(client):
    """A dead regenerate worker leaves a generating output with an expired lease under a done shoot: it is reclaimed
    exactly once and regenerated; the held credit stays held (nothing refunded twice, nothing charged)."""
    from unittest import mock

    from sqlalchemy import text

    from app.db.session import sync_session
    from app.workers.tasks import sweep

    h = await signup(client, f"orphan-{uuid.uuid4().hex[:6]}@example.com")
    g = await ready_Apparel(client, h)
    studio = next(p for p in (await client.get("/v1/presets", headers=h)).json() if p["slug"] == "studio-white")
    with mock.patch("app.workers.outbox.nudge"):
        r = await client.post(
            "/v1/shoots",
            headers={**h, "Idempotency-Key": f"orphan-{uuid.uuid4()}"},
            json={"Apparel_id": g["id"], "preset_id": studio["id"], "num_images": 1},
        )
    assert r.status_code == 201, r.text
    sid = uuid.UUID(r.json()["id"])
    oid = uuid.UUID(r.json()["outputs"][0]["id"])
    with sync_session() as db:
        db.execute(
            text("UPDATE job_outbox SET published_at = now() WHERE payload->>'shoot_id' = :id"), {"id": str(sid)}
        )
        db.execute(text("UPDATE shoots SET status='done', updated_at=now() WHERE id=:id"), {"id": sid})
        db.execute(
            text(
                "UPDATE outputs SET status='generating', claim_owner=gen_random_uuid(), "
                "lease_expires_at = now() - interval '1 minute', updated_at=now() - interval '2 hours' WHERE id=:id"
            ),
            {"id": oid},
        )

    assert sweep()["reclaimed_outputs"] >= 1
    with sync_session() as db:
        image_key = db.execute(text("SELECT image_key FROM outputs WHERE id=:id"), {"id": oid}).scalar_one()
    sweep()  # a second pass must not reclaim (or refund) the finished output again

    with sync_session() as db:
        row = db.execute(text("SELECT status, credit_state FROM outputs WHERE id=:id"), {"id": oid}).one()
        assert row.status in ("ready", "needs_review") and row.credit_state == "held"
        assert db.execute(text("SELECT image_key FROM outputs WHERE id=:id"), {"id": oid}).scalar_one() == image_key
        shoot_status = db.execute(text("SELECT status FROM shoots WHERE id=:id"), {"id": sid}).scalar_one()
    assert shoot_status == "done"
    assert (await client.get("/v1/credits", headers=h)).json()["balance"] == 19


async def test_failed_output_refunds_once_and_ready_outputs_remain_keepable(client):
    """A per-image worker failure refunds only that image and cannot refund twice on redelivery."""
    from sqlalchemy import text

    from app.db.session import sync_session
    from app.modules.credits import ledger
    from app.workers.pipeline import fail_output

    h = await signup(client, f"partial-{uuid.uuid4().hex[:6]}@example.com")
    g = await ready_Apparel(client, h)
    studio = next(p for p in (await client.get("/v1/presets", headers=h)).json() if p["slug"] == "studio-white")
    r = await client.post(
        "/v1/shoots",
        headers={**h, "Idempotency-Key": f"partial-{uuid.uuid4()}"},
        json={"Apparel_id": g["id"], "preset_id": studio["id"], "num_images": 4},
    )
    assert r.status_code == 201, r.text
    shoot = r.json()
    failed, keep = shoot["outputs"][:2]
    sid, failed_id = uuid.UUID(shoot["id"]), uuid.UUID(failed["id"])

    with sync_session() as db:
        db.execute(text("UPDATE outputs SET status='generating' WHERE id=:id"), {"id": failed_id})
        workspace_id = db.execute(text("SELECT workspace_id FROM shoots WHERE id=:id"), {"id": sid}).scalar_one()

    fail_output(failed_id, "provider stopped")
    fail_output(failed_id, "duplicate delivery")

    assert (await client.get("/v1/credits", headers=h)).json()["balance"] == 17
    with sync_session() as db:
        assert ledger.remaining_hold(db, sid) == 3
        failed_releases = db.execute(
            text(
                "SELECT COUNT(*) FROM credit_ledger WHERE ref_type='shoot' AND ref_id=:sid "
                "AND type='release' AND note LIKE :note"
            ),
            {"sid": sid, "note": f"%{failed_id}%"},
        ).scalar_one()
        assert failed_releases == 1

    r = await client.post(f"/v1/shoots/{sid}/outputs/{keep['id']}/keep", headers=h)
    assert r.status_code == 200 and r.json()["kept"]
    with sync_session() as db:
        assert ledger.remaining_hold(db, sid) == 2

    r = await client.post(f"/v1/shoots/{sid}/finalize", headers=h)
    assert r.status_code == 200 and r.json()["finalized"]
    assert (await client.get("/v1/credits", headers=h)).json()["balance"] == 19
    with sync_session() as db:
        assert ledger.balance(db, workspace_id) == ledger.ledger_balance(db, workspace_id) == 19


async def test_custom_prompt_shoot(client):
    """Custom mode stores the brand's prompt, still applies Apparel fidelity rules, and rejects empty prompts."""
    from sqlalchemy import select

    from app.db.models import Output
    from app.db.session import sync_session

    h = await signup(client, f"custom-{uuid.uuid4().hex[:6]}@example.com")
    g = await ready_Apparel(client, h)
    studio = next(p for p in (await client.get("/v1/presets", headers=h)).json() if p["slug"] == "studio-white")
    base = {"Apparel_id": g["id"], "preset_id": studio["id"], "num_images": 1}

    r = await client.post(
        "/v1/shoots",
        headers={**h, "Idempotency-Key": "custom-short-1"},
        json={**base, "prompt_mode": "custom", "custom_prompt": "hi"},
    )
    assert r.status_code == 400 and r.json()["error"]["code"] == "prompt_too_short"

    text = "A woman in her thirties at a sunny Lisbon cafe terrace, laughing, holding a coffee"
    r = await client.post(
        "/v1/shoots",
        headers={**h, "Idempotency-Key": "custom-ok-01"},
        json={**base, "prompt_mode": "custom", "custom_prompt": text},
    )
    assert r.status_code == 201, r.text
    s = r.json()
    assert s["prompt_mode"] == "custom" and s["custom_prompt"] == text
    with sync_session() as db:
        prompt = db.scalar(select(Output.prompt).where(Output.shoot_id == uuid.UUID(s["id"])))
    assert text in prompt and "Apparel (most important)" in prompt and "PHOTO REALISM" in prompt


def test_realistic_prompt_varies_pose_and_keeps_rules():
    from app.ai import prompts

    preset = {"kind": "lifestyle", "prompt_template": "City street."}
    Apparel = {
        "category": "jacket",
        "colours": [{"hex": "#111111"}],
        "confirmed": {"colour_names": ["black"], "must_keep": ["white chest logo"]},
    }
    p0 = prompts.build_prompt(preset, Apparel, None, position=0)
    p1 = prompts.build_prompt(preset, Apparel, None, position=1)
    assert p0 != p1  # different pose per image
    for part in (
        "CAMERA: shot on a full-frame mirrorless camera",
        "PHOTO REALISM",
        "Apparel (most important)",
        "Must keep exactly: white chest logo",
        "colour: black",
        "ordinary-looking",
    ):
        assert part in p0
    flat = prompts.build_prompt({"kind": "flatlay", "prompt_template": "Flat lay."}, Apparel, None)
    assert "MODEL" not in flat and "Pose" not in flat


# ---------------------------------------------------------------- look: styling + model appearance

LOOK_PRESET = {"kind": "lifestyle", "prompt_template": "City street."}
LOOK_Apparel = {"category": "jacket", "colours": [{"hex": "#111111"}], "confirmed": {"colour_names": ["black"]}}


def _model_line(prompt: str) -> str:
    return next(line for line in prompt.split("\n") if line.startswith("MODEL:"))


def test_look_prompt_contains_choices_and_keeps_rules():
    from app.ai import prompts

    look = {"style": "goth_dark", "region": "south_asian", "skin_tone": "deep", "hair": "locs"}
    p = prompts.build_prompt(LOOK_PRESET, LOOK_Apparel, None, look=look)
    for part in (
        prompts.STYLES["goth_dark"],
        prompts.REGIONS["south_asian"],
        prompts.SKIN_TONES["deep"] + " skin",
        prompts.HAIR["locs"],
        prompts.STYLE_RULE,
        "Apparel (most important)",
        "PHOTO REALISM",
    ):
        assert part in p, part
    # MODEL then STYLING come right after the CAMERA line
    lines = p.split("\n")
    assert lines[1].startswith("CAMERA") and lines[2].startswith("MODEL") and lines[3].startswith("STYLING")


def test_look_vary_model_changes_person_but_keeps_fixed_fields():
    from app.ai import prompts

    look = {"vary_model": True, "skin_tone": "tan", "age": "25_34", "extras": ["glasses"]}
    m0 = _model_line(prompts.build_prompt(LOOK_PRESET, LOOK_Apparel, None, position=0, look=look))
    m1 = _model_line(prompts.build_prompt(LOOK_PRESET, LOOK_Apparel, None, position=1, look=look))
    assert m0 != m1
    for fixed in ("tan skin", prompts.AGES["25_34"], "wearing glasses"):
        assert fixed in m0 and fixed in m1
    # deterministic: a redo of the same image gets the same person
    assert m0 == _model_line(prompts.build_prompt(LOOK_PRESET, LOOK_Apparel, None, position=0, look=look))


def test_look_always_has_adult_age():
    from app.ai import prompts

    for look in (None, {}, {"age": "any"}, {"age": "18_24"}, {"vary_model": True}):
        line = _model_line(prompts.build_prompt(LOOK_PRESET, LOOK_Apparel, None, look=look))
        assert "adult aged" in line, line
    custom = prompts.build_prompt(
        LOOK_PRESET, LOOK_Apparel, None, mode="custom", custom_prompt="A cafe terrace", look={"region": "latino"}
    )
    assert "adult aged" in _model_line(custom)


def test_look_brand_model_overrides_appearance_but_not_styling():
    from app.ai import prompts

    look = {"style": "y2k", "region": "south_asian", "skin_tone": "deep", "hair": "locs"}
    p = prompts.build_prompt(LOOK_PRESET, LOOK_Apparel, {"attributes": {}}, look=look)
    assert "South Asian" not in p and "deep brown" not in p and "locs" not in p
    assert prompts.STYLES["y2k"] in p and "BRAND MODEL photos" in p


def test_look_custom_mode_only_adds_explicit_choices_and_flatlay_skips_model():
    from app.ai import prompts

    plain = prompts.build_prompt(LOOK_PRESET, LOOK_Apparel, None, mode="custom", custom_prompt="A cafe terrace")
    assert "MODEL:" not in plain and "STYLING:" not in plain
    flat = prompts.build_prompt(
        {"kind": "flatlay", "prompt_template": "Flat lay."},
        LOOK_Apparel,
        None,
        look={"style": "y2k", "region": "black"},
    )
    assert "MODEL" not in flat and prompts.STYLES["y2k"] not in flat and prompts.STYLE_RULE in flat
    custom_flat = prompts.build_prompt(
        {"kind": "flatlay", "prompt_template": "Flat lay."},
        LOOK_Apparel,
        None,
        mode="custom",
        custom_prompt="A folded jacket on a linen surface",
    )
    assert prompts.ANATOMY_RULES not in custom_flat and prompts.LEGACY_REALISM_RULES not in custom_flat


async def test_look_api_validation_storage_and_options(client):
    h = await signup(client, f"look-{uuid.uuid4().hex[:6]}@example.com")
    g = await ready_Apparel(client, h)
    studio = next(p for p in (await client.get("/v1/presets", headers=h)).json() if p["slug"] == "studio-white")
    base = {"Apparel_id": g["id"], "preset_id": studio["id"], "num_images": 1}

    r = await client.post(
        "/v1/shoots", headers={**h, "Idempotency-Key": "look-bad-0001"}, json={**base, "look": {"style": "disco"}}
    )
    assert r.status_code == 422, r.text

    look = {"style": "korean_minimal", "region": "east_asian", "extras": ["freckles"], "vary_model": True}
    r = await client.post("/v1/shoots", headers={**h, "Idempotency-Key": "look-ok-00001"}, json={**base, "look": look})
    assert r.status_code == 201, r.text
    stored = r.json()["look"]
    assert stored["style"] == "korean_minimal" and stored["region"] == "east_asian" and stored["vary_model"]
    assert stored["age"] == "any" and stored["extras"] == ["freckles"]

    opts = (await client.get("/v1/look-options", headers=h)).json()
    assert {"value": "goth_dark", "label": "Goth / dark"} in opts["style"]
    assert all(o["swatch"] for o in opts["skin_tone"] if o["value"] != "any")
    assert {o["value"] for o in opts["hair"]} >= {"locs", "wolf_cut", "hijab"}
