import pytest
from pydantic import ValidationError

from app.ai.tools import registry


def test_registry():
    assert list(registry) == [
        "ai_model_tryon",
        "dress_tryon",
        "change_pose",
        "model_changer",
        "photo_angle",
        "change_scene",
        "colour_changer",
        "remove_background",
        "enhance_image",
        "flatlay",
        "scenario_shoot",
    ]
    for tool in registry.values():
        with pytest.raises(ValidationError) as err:
            tool.Params.model_validate({"unknown": True})
        assert any(e["type"] == "extra_forbidden" for e in err.value.errors())


@pytest.mark.asyncio(loop_scope="session")
async def test_chain_scope_redo_and_cursor(client):
    import uuid

    from app.db.models import Output
    from app.db.session import sync_session
    from tests.conftest import Apparel_photo, signup, upload

    owner = await signup(client, f"{uuid.uuid4().hex}@example.com")
    other = await signup(client, f"{uuid.uuid4().hex}@example.com")
    key = await upload(client, owner, Apparel_photo(size=(480, 640)))
    url = "/v1/tools/enhance_image/jobs"

    async def start(headers, **source):
        return await client.post(
            url,
            headers={**headers, "Idempotency-Key": str(uuid.uuid4())},
            json={**source, "params": {"upscale": "1x", "real_person": False}},
        )

    first = (await start(owner, source_keys=[key])).json()
    sid = first["id"]
    job_url = f"/v1/shoots/{sid}"
    output = (await client.get(job_url, headers=owner)).json()["outputs"][0]
    oid = output["id"]
    with sync_session() as db:
        old_attempt = db.get(Output, uuid.UUID(oid)).generation_meta["generation_attempt_id"]
        old_nonce = db.get(Output, uuid.UUID(oid)).attempt_nonce
    assert (await start(other, source_output_id=oid)).status_code == 404
    assert (await start(other, source_keys=[key])).status_code == 403
    second = await start(owner, source_output_id=oid)
    assert second.status_code == 201, second.text
    page = (await client.get(url + "?limit=1", headers=owner)).json()
    assert page["items"][0]["id"] == second.json()["id"]
    more = (await client.get(url + "?cursor=" + page["next_cursor"], headers=owner)).json()
    assert [s["id"] for s in more["items"]] == [sid]
    redo = await client.post(f"{job_url}/outputs/{oid}/redo", headers=owner, json={"reason": "other"})
    assert redo.status_code == 200
    with sync_session() as db:
        new = db.get(Output, uuid.UUID(oid))
        # The redo is a new, selected generation attempt with a fresh per-try nonce (never a provider seed).
        assert new.generation_meta["generation_attempt_id"] != old_attempt and new.model == "enhance_image"
        assert new.redo_count == 1 and new.attempt_nonce != old_nonce
    assert (await client.get(job_url, headers=owner)).json()["params"] == first["params"]
