import io
import json
import random
import uuid
from types import SimpleNamespace as NS

import pytest
from PIL import Image

from app.modules.scenarios.library import ReferenceTags, choose_reference


def ref(i, q=5, **tags):
    base = dict(framing="full_body", camera_angle="front", time_of_day="day")
    return NS(id=f"r{i}", quality_score=q, **{**base, **tags})


def test_choose_best_quality_and_relax_order():
    a, b = ref(1, 9, framing="half_body"), ref(2, 4, camera_angle="side", time_of_day="night")
    # exact match on all three
    assert choose_reference([a, b], {"camera_angle": "side", "time_of_day": "night"})[0] is b
    # no close_up at all: framing is dropped first, the angle + time still match b
    got, applied = choose_reference([a, b], {"framing": "close_up", "camera_angle": "side", "time_of_day": "night"})
    assert got is b and applied == {"camera_angle": "side", "time_of_day": "night"}
    # nothing is side + day: framing, then angle relaxed; time_of_day=day kept
    got, applied = choose_reference([a, b], {"framing": "close_up", "camera_angle": "side", "time_of_day": "day"})
    assert got is a and applied == {"time_of_day": "day"}
    assert choose_reference([], {"time_of_day": "day"}) == (None, {})


def test_redo_avoids_previous_without_relaxing():
    refs = [ref(1, 9), ref(2, 6), ref(3, 9, time_of_day="night")]
    got, applied = choose_reference(refs, {"time_of_day": "day"}, avoid=[{"r1"}])
    assert got.id == "r2" and applied == {"time_of_day": "day"}  # next best of the SAME filters
    # only one fits: it is reused rather than breaking the filters
    assert choose_reference(refs, {"time_of_day": "night"}, avoid=[{"r3"}])[0].id == "r3"
    # ties are random
    seen = {choose_reference([ref(1, 7), ref(2, 7)], {}, rng=random.Random(s))[0].id for s in range(20)}
    assert seen == {"r1", "r2"}


def test_tags_are_strict():
    good = dict(
        file="a.jpg",
        gender="female",
        setting="staircase",
        time_of_day="night",
        camera_angle="side",
        framing="full_body",
        pose="sitting",
        background="stone steps",
        lighting="neon",
        mood="moody",
        quality_score=8,
    )
    ReferenceTags.model_validate(good)
    for bad in ({"gender": "other"}, {"quality_score": 11}, {"setting": "beach"}, {"extra": 1}):
        with pytest.raises(ValueError):
            ReferenceTags.model_validate({**good, **bad})


LIBRARY = {
    "f_stairs_sunset.jpg": ("female", "staircase", "golden_hour_sunset", "three_quarter", "full_body", 9),
    "f_stairs_day.jpg": ("female", "staircase", "day", "front", "full_body", 7),
    "f_studio.png": ("female", "studio", "studio_light", "front", "half_body", 8),
    "m_street_night.webp": ("male", "street", "night", "side", "full_body", 6),
}


def fake_tagger(path):
    g, s, t, a, f, q = LIBRARY[path.name]
    return ReferenceTags(
        file=path.name,
        gender=g,
        setting=s,
        time_of_day=t,
        camera_angle=a,
        framing=f,
        pose="leaning on railing",
        background="grey stone",
        lighting="soft light",
        mood="calm",
        quality_score=q,
    )


@pytest.mark.asyncio(loop_scope="session")
async def test_index_api_generate_and_redo(client, tmp_path):
    from app.db.models import Output
    from app.db.session import sync_session
    from app.modules.scenarios import indexer
    from tests.conftest import Apparel_photo, signup, upload

    for i, name in enumerate(LIBRARY):
        buf = io.BytesIO()
        Image.new("RGB", (500, 700), (30 * i, 80, 120)).save(
            buf, "PNG" if name.endswith("png") else "WEBP" if name.endswith("webp") else "JPEG"
        )
        (tmp_path / name).write_bytes(buf.getvalue())
    (tmp_path / "notes.txt").write_text("ignored")
    stats = indexer.run(tmp_path, tagger=fake_tagger)
    assert stats["tagged"] == 4
    assert len(json.loads((tmp_path / "model_library.json").read_text())) == 4
    assert indexer.run(tmp_path, tagger=fake_tagger)["unchanged"] == 4  # re-run is incremental

    h = await signup(client, f"{uuid.uuid4().hex}@example.com")
    genders = (await client.get("/v1/models/genders", headers=h)).json()
    assert [g["gender"] for g in genders] == ["female", "male"] and all(g["cover_url"] for g in genders)

    female = {s["slug"]: s for s in (await client.get("/v1/scenarios?gender=female", headers=h)).json()}
    assert set(female) == {"studio", "outdoor-daylight", "staircase", "golden-hour", "random"}
    assert female["staircase"]["count"] == 2 and female["random"]["count"] == 3
    male = {s["slug"] for s in (await client.get("/v1/scenarios?gender=male", headers=h)).json()}
    assert male == {"street", "night", "random"}

    opts = (await client.get("/v1/scenarios/staircase/options?gender=female", headers=h)).json()
    assert [o["value"] for o in opts["time_of_day"]] == ["day", "golden_hour_sunset"]
    assert [o["value"] for o in opts["framing"]] == ["full_body"]
    assert (await client.get("/v1/scenarios/terrace/options?gender=female", headers=h)).status_code == 404

    key = await upload(client, h, Apparel_photo(size=(600, 800)))
    garment = (
        await client.post(
            "/v1/Apparels", headers=h, json={"name": "Jacket", "category": "jacket", "source_keys": [key]}
        )
    ).json()
    url, headers = "/v1/generate/photoshoot", {**h, "Idempotency-Key": str(uuid.uuid4())}
    body = {
        "article_image_id": garment["id"],
        "article_type": "denim jacket",
        "gender": "female",
        "scenario_slug": "terrace",
    }
    r = await client.post(url, headers=headers, json=body)
    assert r.status_code == 422 and r.json()["error"]["code"] == "scenario_unavailable"
    body.update(scenario_slug="staircase", time_of_day="golden_hour_sunset", framing="close_up")
    r = await client.post(url, headers=headers, json=body)
    assert r.status_code == 201, r.text
    shoot = (await client.get(f"/v1/shoots/{r.json()['id']}", headers=h)).json()
    assert shoot["status"] == "done" and shoot["tool"] == "scenario_shoot"
    out = shoot["outputs"][0]
    first = out["scenario_reference"]
    # close_up does not exist, so framing was relaxed; the sunset photo still wins
    assert first["file"] == "f_stairs_sunset.jpg"
    assert first["applied_filters"] == {"time_of_day": "golden_hour_sunset"}
    with sync_session() as db:
        prompt = db.get(Output, uuid.UUID(out["id"])).prompt
    assert "denim jacket" in prompt and "golden-hour" in prompt and "female model" in prompt
    assert (await client.get("/v1/credits", headers=h)).json()["balance"] == 19

    # Redo: only one sunset photo fits, so it is reused; without the time filter a redo moves to the other photo
    sid = shoot["id"]
    await client.post(f"/v1/shoots/{sid}/outputs/{out['id']}/redo", headers=h, json={"reason": "pose"})
    again = (await client.get(f"/v1/shoots/{sid}", headers=h)).json()["outputs"][0]["scenario_reference"]
    assert again["file"] == "f_stairs_sunset.jpg"

    body.pop("time_of_day"), body.pop("framing")
    r = await client.post(url, headers={**h, "Idempotency-Key": str(uuid.uuid4())}, json=body)
    s2 = (await client.get(f"/v1/shoots/{r.json()['id']}", headers=h)).json()
    o2 = s2["outputs"][0]
    assert o2["scenario_reference"]["file"] == "f_stairs_sunset.jpg"  # highest quality first
    await client.post(f"/v1/shoots/{s2['id']}/outputs/{o2['id']}/redo", headers=h, json={"reason": "pose"})
    o2 = (await client.get(f"/v1/shoots/{s2['id']}", headers=h)).json()["outputs"][0]
    assert o2["scenario_reference"]["file"] == "f_stairs_day.jpg"
    assert (await client.post(f"/v1/shoots/{sid}/finalize", headers=h)).json()["finalized"]
    assert (await client.post(f"/v1/shoots/{s2['id']}/finalize", headers=h)).json()["finalized"]
    assert (await client.get("/v1/credits", headers=h)).json()["balance"] == 20

    # removing a file from the library removes it from the scenarios
    (tmp_path / "m_street_night.webp").unlink()
    assert indexer.run(tmp_path, tagger=fake_tagger)["removed"] == 1
    assert (await client.get("/v1/scenarios?gender=male", headers=h)).json() == []
