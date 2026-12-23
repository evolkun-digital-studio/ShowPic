"""Protected previews: unkept images reach the browser only as a small watermarked JPEG with a forensic mark, kept
images as a clean display copy, raw generated files never; the trace endpoint finds the output behind a capture."""

import io
import json
import re
import uuid
from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image
from sqlalchemy import select, update

from app.ai import protection
from app.core import storage
from app.core.config import settings
from app.core.filetokens import make_file_token, read_file_token
from app.db.models import Member, Output
from app.db.session import sync_session
from app.workers import pipeline
from app.workers.tasks import build_previews
from tests.conftest import get_url, signup, upload
from tests.test_cleaning import db_output, keep, make_shoot

pytestmark = pytest.mark.asyncio(loop_scope="session")

FILE_TOKEN = re.compile(r"/v1/files/([A-Za-z0-9_\-]+\.[A-Za-z0-9_\-]+\.[A-Za-z0-9_\-]+)")


def rgb(data: bytes) -> np.ndarray:
    return np.asarray(Image.open(io.BytesIO(data)).convert("RGB"), dtype=np.int16)


def jpeg(img: Image.Image, quality: int) -> bytes:
    buf = io.BytesIO()
    img.convert("RGB").save(buf, "JPEG", quality=quality)
    return buf.getvalue()


def owner_of(workspace_id) -> uuid.UUID:
    with sync_session() as db:
        return db.scalar(select(Member.user_id).where(Member.workspace_id == workspace_id, Member.role == "owner"))


def signed_keys(payload) -> list[str]:
    """Every storage key a response lets the browser load (file tokens decoded)."""
    text_ = payload if isinstance(payload, str) else json.dumps(payload, default=str)
    return [read_file_token(t, "get") for t in FILE_TOKEN.findall(text_)]


def assert_no_raw(payload, raw_keys: set[str]) -> None:
    text_ = payload if isinstance(payload, str) else json.dumps(payload, default=str)
    for key in raw_keys:
        assert key not in text_, f"raw key {key} leaked"
    for key in signed_keys(text_):
        assert not storage.is_raw_output(key), f"signed raw file {key}"


FIXED_SEED = 424242  # not a multiple of 5: the mock provider shifts the hue of every 5th seed on purpose


async def test_unkept_output_is_a_watermarked_forensically_marked_preview(client, monkeypatch):
    # Deterministic picture: the mock draws "seed N" and jitters the garment by seed. One constant seed for every
    # image, because a shoot's images are generated in parallel threads in no fixed order.
    monkeypatch.setattr(pipeline, "random", SimpleNamespace(randint=lambda a, b: FIXED_SEED))
    h, shoot, usable = await make_shoot(client, n=2)
    o = usable[0]
    row = db_output(o["id"])
    assert o["preview"] is True and not o["kept"]
    assert signed_keys(o["image_url"]) == [row.preview_key]
    assert row.preview_key.startswith(f"ws/{row.workspace_id}/previews/{row.shoot_id}/{row.position}-")
    assert row.preview_key.endswith(".jpg")

    r = await get_url(client, o["image_url"])
    assert r.status_code == 200
    preview = Image.open(io.BytesIO(r.content))
    assert preview.format == "JPEG" and max(preview.size) <= settings.preview_max_side == 1024

    # Visible watermark: the same preview rendered with the same forensic mark but no visible watermark -> only the
    # tiles and the badge differ. (Comparing against a plain resize also counted the forensic mark, whose bits come
    # from the random output and owner ids: in the untouched corner it crossed the threshold in ~1 run of 7.)
    raw = storage.get_bytes(row.image_key)
    original = Image.open(io.BytesIO(raw)).convert("RGB")
    assert max(original.size) > 1024  # the raw file is full resolution; the browser never gets it
    mark = protection.payload(uuid.UUID(o["id"]), owner_of(row.workspace_id))
    monkeypatch.setattr(settings, "preview_watermark", False)
    plain = protection.render_preview(raw, mark=mark)
    monkeypatch.setattr(settings, "preview_watermark", True)
    diff = np.abs(rgb(r.content) - rgb(plain)).max(axis=2)
    w, ht = preview.size
    centers = protection.tile_centers(w, ht)
    assert len(centers) == 12  # 3 x 4 grid
    for cx, cy in (centers[0], centers[4], centers[11]):  # top-left, middle, bottom-right tiles
        r_ = w // 12  # the stamp's middle: letters and their soft shadow
        tile = diff[cy - r_ : cy + r_, cx - r_ : cx + r_]
        assert (tile > 6).mean() > 0.08, f"no SHOWPIC tile at {(cx, cy)}"
    between = diff[: ht // 40, : w // 40]  # the top-left corner lies between tiles: (almost) untouched
    assert (between > 6).mean() < 0.02
    badge = diff[int(ht * 0.93) :, int(w * 0.55) :]
    assert badge.mean() > 25, "SHOWPIC · PREVIEW badge missing"

    # Forensic watermark: decodes back to this output id (and the workspace owner), not to its sibling
    ev_output, ev_owner = protection.soft_bits(preview.convert("RGB"))
    half = protection.PAYLOAD_BITS // 2
    owner = owner_of(row.workspace_id)
    signs = protection.candidate_signs([protection.payload(uuid.UUID(x["id"]), owner) for x in usable])
    z_output, z_owner = signs[:, :half] @ ev_output, signs[:, half:] @ ev_owner
    assert z_output[0] >= protection.MATCH_Z and z_owner[0] >= protection.OWNER_Z
    assert abs(z_output[1]) < 4  # the sibling's id does not match
    bits = (np.concatenate([ev_output, ev_owner]) > 0).astype(np.uint8)
    decoded = np.packbits(bits).tobytes()
    agree = np.mean(np.unpackbits(np.frombuffer(decoded[:16], np.uint8)) == np.unpackbits(
        np.frombuffer(uuid.UUID(o["id"]).bytes, np.uint8)))  # fmt: skip
    assert agree > 0.9
    assert row.generation_meta["preview"] == {
        "version": protection.PREVIEW_VERSION, "owner": str(owner), "size": list(preview.size),
        "watermark": True, "forensic": True,
    }  # fmt: skip


async def test_discarded_generation_deletes_all_new_storage_objects(client, monkeypatch):
    """A lost output CAS must not strand any object written before it: the preview is deleted at once, and the raw
    provider candidate is kept only as discarded lineage until the retention task deletes it."""
    from app.db.models import GenerationAttempt
    from app.workers import pipeline
    from app.workers.tasks import cleanup_candidates

    _, shoot, usable = await make_shoot(client, n=2)
    sid, oid = uuid.UUID(shoot["id"]), uuid.UUID(usable[0]["id"])
    with sync_session() as db:
        db.execute(update(Output).where(Output.id == oid).values(status="pending"))
        assert pipeline.claim_output(db, oid)

    written = []
    put_bytes = storage.put_bytes

    def put_then_lose_cas(key, data, content_type="image/png"):
        put_bytes(key, data, content_type)
        written.append(key)
        if "/previews/" in key:
            pipeline.fail_output(oid, "sweeper won")

    monkeypatch.setattr(storage, "put_bytes", put_then_lose_cas)

    assert pipeline.generate_output(sid, oid) == "discarded"
    monkeypatch.setattr(storage, "put_bytes", put_bytes)
    assert {key.split("/")[2] for key in written} == {"previews", "candidates"}  # no display copy before KEEP
    preview = next(k for k in written if "/previews/" in k)
    candidates = [k for k in written if "/candidates/" in k]
    assert storage.head(preview) is None
    with sync_session() as db:
        rows = db.scalars(select(GenerationAttempt).where(GenerationAttempt.candidate_key.in_(candidates))).all()
    assert len(rows) == len(candidates) and all(r.discarded and not r.selected for r in rows)
    cleanup_candidates(days=0)
    assert all(storage.head(key) is None for key in written)


async def test_kept_output_shows_a_clean_display_copy(client):
    h, shoot, usable = await make_shoot(client, n=2)
    o = usable[0]
    kept = await keep(client, h, shoot, o)
    row = db_output(o["id"])
    assert kept["kept"] and kept["preview"] is False
    assert kept["image_url"] != o["image_url"]
    assert signed_keys(kept["image_url"]) == [row.display_key] and row.display_key != row.preview_key
    shown = await get_url(client, kept["image_url"])
    display = Image.open(io.BytesIO(shown.content))
    assert max(display.size) <= settings.display_max_side
    # No visible watermark: matches the original scaled to the same size
    original = Image.open(io.BytesIO(storage.get_bytes(row.image_key))).convert("RGB").resize(display.size)
    assert np.abs(rgb(shown.content) - np.asarray(original, dtype=np.int16)).mean() < 3
    # The detail page shows it too; full resolution stays behind the metadata-cleaned download
    view = (await client.get(f"/v1/shoots/{shoot['id']}", headers=h)).json()
    mine = next(x for x in view["outputs"] if x["id"] == o["id"])
    assert signed_keys(mine["image_url"]) == [row.display_key]
    assert mine["download_url"].endswith(f"/outputs/{o['id']}/download")


async def test_raw_files_never_reach_the_browser(client):
    h, shoot, usable = await make_shoot(client, n=2)
    with sync_session() as db:
        raw = set(db.scalars(select(Output.image_key).where(Output.shoot_id == uuid.UUID(shoot["id"]))).all())
    assert raw

    # A tool job whose input is an unkept generated image: its "Before" must be the preview, not the raw file
    job = await client.post(
        "/v1/tools/enhance_image/jobs",
        headers={**h, "Idempotency-Key": uuid.uuid4().hex},
        json={"source_output_id": usable[0]["id"], "params": {"upscale": "2x", "consent_confirmed": True}},
    )
    assert job.status_code == 201, job.text
    source_keys = signed_keys(job.json()["source_url"])
    assert source_keys == [db_output(usable[0]["id"]).preview_key]
    with sync_session() as db:
        raw |= set(db.scalars(select(Output.image_key).where(Output.shoot_id == uuid.UUID(job.json()["id"]))).all())

    responses = [
        job.text,
        (await client.get(f"/v1/shoots/{shoot['id']}", headers=h)).text,
        (await client.get(f"/v1/shoots/{job.json()['id']}", headers=h)).text,
        (await client.get("/v1/shoots", headers=h)).text,
        (await client.get("/v1/tools/ai_model_tryon/jobs", headers=h)).text,
        (await client.get("/v1/tools/enhance_image/jobs", headers=h)).text,
        (
            await client.post(
                f"/v1/shoots/{shoot['id']}/outputs/{usable[1]['id']}/redo", headers=h, json={"reason": "pose"}
            )
        ).text,  # fmt: skip
        json.dumps(await keep(client, h, shoot, usable[0])),
        (await client.post(f"/v1/shoots/{shoot['id']}/finalize", headers=h)).text,
    ]
    with sync_session() as db:  # the redo made a new raw file
        raw |= set(db.scalars(select(Output.image_key).where(Output.shoot_id == uuid.UUID(shoot["id"]))).all())
    for body in responses:
        assert_no_raw(body, raw)

    # Even a hand-made token for a raw file is refused, and the signer refuses raw keys
    some_raw = next(iter(raw))
    assert storage.presign_get(some_raw) is None
    r = await client.get(f"/v1/files/{make_file_token(some_raw, 'get')}")
    assert r.status_code == 404


async def test_build_previews_backfills_old_and_outdated_outputs(client):
    h, shoot, usable = await make_shoot(client, n=2)
    ids = [uuid.UUID(o["id"]) for o in usable]
    with sync_session() as db:
        db.execute(update(Output).where(Output.id == ids[0]).values(preview_key=None, display_key=None))
        old = db.get(Output, ids[1])
        old.generation_meta = {**old.generation_meta, "preview": {**old.generation_meta["preview"], "version": 1}}
        old_key = old.preview_key

    summary = build_previews()
    assert summary["errors"] == 0 and summary["built"] >= 2
    assert db_output(usable[0]["id"]).preview_key and db_output(usable[1]["id"]).preview_key != old_key
    assert db_output(usable[1]["id"]).generation_meta["preview"]["version"] == protection.PREVIEW_VERSION
    assert build_previews()["built"] == 0  # idempotent
    assert build_previews(force=True)["built"] >= 2  # force rebuilds everything


async def test_ready_output_never_has_a_null_image_url(client):
    h, shoot, usable = await make_shoot(client, n=2)
    ids = [uuid.UUID(o["id"]) for o in usable]
    with sync_session() as db:  # e.g. made before previews existed, or the preview build failed
        db.execute(update(Output).where(Output.id.in_(ids)).values(preview_key=None, display_key=None))
    view = (await client.get(f"/v1/shoots/{shoot['id']}", headers=h)).json()
    for o in view["outputs"]:
        if o["status"] in ("ready", "needs_review"):
            assert o["image_url"], o
            assert signed_keys(o["image_url"]) == [db_output(o["id"]).preview_key]
    listed = (await client.get("/v1/shoots", headers=h)).json()
    assert all(o["image_url"] for s in listed for o in s["outputs"] if o["status"] in ("ready", "needs_review"))


async def test_outdated_preview_is_rebuilt_on_the_next_request(client):
    h, shoot, usable = await make_shoot(client, n=2)
    oid = uuid.UUID(usable[0]["id"])
    with sync_session() as db:
        row = db.get(Output, oid)
        row.generation_meta = {**row.generation_meta, "preview": {**row.generation_meta["preview"], "version": 1}}
        old_key = row.preview_key
    from app.core.redis import sync_redis

    sync_redis.delete(f"preview-refresh:{oid}")
    await client.get(f"/v1/shoots/{shoot['id']}", headers=h)  # serves the old preview, enqueues a rebuild
    row = db_output(usable[0]["id"])  # Celery runs inline in tests, so the rebuild is done
    assert row.preview_key != old_key and row.generation_meta["preview"]["version"] == protection.PREVIEW_VERSION


async def test_keep_builds_a_missing_display_copy(client):
    h, shoot, usable = await make_shoot(client, n=2)
    with sync_session() as db:
        db.execute(update(Output).where(Output.id == uuid.UUID(usable[0]["id"])).values(display_key=None))
    kept = await keep(client, h, shoot, usable[0])
    assert kept["preview"] is False and signed_keys(kept["image_url"]) == [db_output(usable[0]["id"]).display_key]


async def test_trace_image_finds_the_output_behind_a_screenshot(client):
    h, shoot, usable = await make_shoot(client, n=3)
    o = usable[1]
    preview = Image.open(io.BytesIO((await get_url(client, o["image_url"])).content)).convert("RGB")

    def post(headers, data: bytes, content_type="image/jpeg"):
        files = {"file": ("leak.jpg", data, content_type)}
        return client.post("/v1/admin/trace-image", headers=headers, files=files)

    # A screenshot-like copy: re-saved as JPEG at the preview size
    r = await post(h, jpeg(preview, 85))
    assert r.status_code == 200, r.text
    found = r.json()
    assert found["found"] is True and found["output_id"] == o["id"], found
    assert found["shoot"]["id"] == shoot["id"] and found["workspace"]["id"] == str(db_output(o["id"]).workspace_id)
    assert found["created_at"] and found["confidence_z"] >= protection.MATCH_Z

    # A retina screenshot (2x, PNG) of the same preview is found too
    big = preview.resize((preview.width * 2, preview.height * 2), Image.LANCZOS)
    buf = io.BytesIO()
    big.save(buf, "PNG")
    r = await post(h, buf.getvalue(), "image/png")
    assert r.json()["found"] is True and r.json()["output_id"] == o["id"]

    # An image without a mark is not found
    row = db_output(o["id"])
    clean = Image.open(io.BytesIO(storage.get_bytes(row.image_key))).resize(preview.size)
    assert (await post(h, jpeg(clean, 85))).json()["found"] is False

    # Another workspace's owner cannot trace (and so learn about) this workspace's images
    other = await signup(client, f"other-{uuid.uuid4().hex[:6]}@example.com")
    assert (await post(other, jpeg(preview, 85))).json()["found"] is False


async def test_before_image_of_an_upload_is_not_watermarked(client):
    h = await signup(client, f"before-{uuid.uuid4().hex[:6]}@example.com")
    from tests.conftest import Apparel_photo

    key = await upload(client, h, Apparel_photo(size=(600, 800)))
    r = await client.post(
        "/v1/tools/remove_background/jobs",
        headers={**h, "Idempotency-Key": uuid.uuid4().hex},
        json={"source_keys": [key], "params": {"subject": "product", "background": "transparent"}},
    )
    assert r.status_code == 201, r.text
    job = r.json()
    before = signed_keys(job["source_url"])
    assert len(before) == 1 and "/inputs/" in before[0]  # the user's own (re-encoded) upload, shown as is
    out = job["outputs"][0]
    assert out["preview"] and signed_keys(out["image_url"]) == [db_output(out["id"]).preview_key]
