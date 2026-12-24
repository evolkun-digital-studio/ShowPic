"""Generation time: retry only below QA_RETRY_THRESHOLD, full timings per attempt, per-priority parallelism,
one cloth segmentation at a time, the garment fetched once per worker, preview-route quality."""

import threading
import time
import uuid

import numpy as np
import pytest
from PIL import Image
from sqlalchemy import select

from app.ai import imaging, qa
from app.ai.providers.mock import MockProvider
from app.core import storage
from app.core.config import settings
from app.db.models import Output, OutputAttempt
from app.db.session import sync_session
from app.workers import pipeline
from tests.conftest import signup
from tests.test_flow import ready_Apparel


@pytest.fixture
def provider_spy(monkeypatch):
    calls = []
    original = MockProvider.generate

    def spy(self, req):
        calls.append(req)
        return original(self, req)

    monkeypatch.setattr(MockProvider, "generate", spy)
    return calls


def fixed_scores(monkeypatch, *scores):
    """qa.score returns these scores in order (the real report otherwise)."""
    real = qa.score
    queue = list(scores)

    def fake(*a, **k):
        report = real(*a, **k)
        report["score"] = report["garment_score"] = queue.pop(0) if queue else report["score"]
        return report

    monkeypatch.setattr(qa, "score", fake)


async def one_image_shoot(client, h, g, presets, key, **extra):
    r = await client.post(
        "/v1/shoots",
        headers={**h, "Idempotency-Key": key},
        json={"Apparel_id": g["id"], "preset_id": presets["street-lifestyle"]["id"], "num_images": 1, **extra},
    )
    assert r.status_code == 201, r.text
    return r.json()


@pytest.mark.asyncio(loop_scope="session")
async def test_retry_only_below_the_retry_threshold(client, provider_spy, monkeypatch):
    monkeypatch.setattr(settings, "qa_pass_threshold", 0.80)
    monkeypatch.setattr(settings, "qa_retry_threshold", 0.65)
    h = await signup(client, f"speed-{uuid.uuid4().hex[:6]}@example.com")
    g = await ready_Apparel(client, h)
    presets = {p["slug"]: p for p in (await client.get("/v1/presets", headers=h)).json()}

    fixed_scores(monkeypatch, 0.78)  # below the pass bar, above the retry bar: no second provider call
    s = await one_image_shoot(client, h, g, presets, f"speed-a-{uuid.uuid4().hex[:6]}")
    assert len(provider_spy) == 1
    with sync_session() as db:
        out = db.get(Output, uuid.UUID(s["outputs"][0]["id"]))
        assert out.status == "needs_review" and len(out.qa_details["tries"]) == 1

    provider_spy.clear()
    fixed_scores(monkeypatch, 0.50, 0.70)  # below the retry bar: one retry, the better image is kept
    s = await one_image_shoot(client, h, g, presets, f"speed-b-{uuid.uuid4().hex[:6]}")
    assert len(provider_spy) == 2
    with sync_session() as db:
        out = db.get(Output, uuid.UUID(s["outputs"][0]["id"]))
        assert [t["score"] for t in out.qa_details["tries"]] == [0.5, 0.7] and float(out.qa_score) == 0.7
        attempt = db.scalar(select(OutputAttempt).where(OutputAttempt.output_id == out.id))
    t = attempt.timings
    assert t["qa_tries"] == 2  # every try counted (it used to record the kept try's number)
    for k in ("generate_ms", "provider_ms", "qa_ms", "preview_ms", "fingerprint_ms", "upload_ms", "total_ms"):
        assert isinstance(t[k], int) and t[k] >= 0, k
    assert t["total_ms"] >= t["generate_ms"] >= t["qa_ms"]
    assert all("provider_ms" in x and "qa_ms" in x for x in out.qa_details["tries"])


@pytest.mark.asyncio(loop_scope="session")
async def test_outputs_are_queued_per_priority(client):
    """Phase 1 replaced run_shoot's in-task thread pool with one outbox job per output: concurrency is the worker
    pool + the in-flight caps. Priority picks the queue (exports go to the post-process pool)."""
    from sqlalchemy import update

    from app.db.models import JobOutbox, Shoot
    from app.workers import tasks

    h = await signup(client, f"prio-{uuid.uuid4().hex[:6]}@example.com")
    g = await ready_Apparel(client, h)
    presets = {p["slug"]: p for p in (await client.get("/v1/presets", headers=h)).json()}
    shoot = await one_image_shoot(client, h, g, presets, f"prio-{uuid.uuid4().hex}")
    sid = uuid.UUID(shoot["id"])
    for priority, queue in (("exports", "postprocess-exports"), ("batch", "realtime-generation"),
                            ("realtime", "realtime-generation")):
        with sync_session() as db:
            db.execute(update(Shoot).where(Shoot.id == sid).values(priority=priority, status="queued",
                                                                    attempts=Shoot.attempts + 1))
            db.execute(update(Output).where(Output.shoot_id == sid).values(status="pending"))
        with pytest.MonkeyPatch.context() as mp:
            mp.setattr("app.workers.outbox.nudge", lambda *k: None)  # inspect the row, do not run the job
            mp.setattr(tasks.pipeline, "claim_shoot", lambda s: True)
            tasks.run_shoot.run(str(sid))
        with sync_session() as db:
            row = db.scalars(select(JobOutbox).where(JobOutbox.logical_key.like("shoots.generate_output:%"),
                                                     JobOutbox.payload["output_id"].astext == shoot["outputs"][0]["id"])
                             .order_by(JobOutbox.created_at.desc())).first()
        assert row.queue == queue, priority


def test_one_segmentation_at_a_time(monkeypatch):
    active, peak, lock = [0], [0], threading.Lock()

    class Session:
        def predict(self, img):
            with lock:
                active[0] += 1
                peak[0] = max(peak[0], active[0])
            time.sleep(0.05)
            with lock:
                active[0] -= 1
            return [Image.new("L", img.size, 255)] * 3

    monkeypatch.setattr(imaging, "_cloth_seg_session", lambda: Session())
    img = Image.new("RGB", (256, 384), (10, 20, 30))
    threads = [threading.Thread(target=imaging.output_Apparel_mask, args=(img, "tshirt")) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert peak[0] == settings.qa_segmentation_concurrency == 1


def test_garment_fetched_once_per_worker(monkeypatch):
    """Phase 1 cache: the garment body is fetched once per process and re-validated by ETag (HEAD only) after."""
    from app.workers import artifacts

    artifacts.clear_memory_cache()
    key = f"test/{uuid.uuid4()}/clean.png"
    buf = __import__("io").BytesIO()
    Image.fromarray(np.full((64, 48, 3), (30, 60, 200), dtype=np.uint8)).save(buf, "PNG")
    storage.put_bytes(key, buf.getvalue(), "image/png")
    fetches = []
    real = storage.get_bytes
    monkeypatch.setattr(storage, "get_bytes", lambda k: fetches.append(k) or real(k))
    first = artifacts.object_bytes(key)
    assert artifacts.object_bytes(key) == first == buf.getvalue() and fetches == [key]


def test_preview_route_uses_preview_quality(monkeypatch):
    from types import SimpleNamespace

    from app.ai.providers.base import GenerationRequest

    seen = []
    monkeypatch.setattr(pipeline, "route", lambda name: [(SimpleNamespace(name="x", generate=lambda r: seen.append(
        (name, r.quality)) or SimpleNamespace()), "m")])  # fmt: skip
    monkeypatch.setattr(pipeline, "_record_call", lambda *a, **k: None)
    monkeypatch.setattr(pipeline, "sync_session", lambda: __import__("contextlib").nullcontext())
    for route_name, expected in (("preview", settings.image_quality_preview), ("final", "high"), (None, "high")):
        shoot = SimpleNamespace(preset_snapshot={"model_route": route_name} if route_name else {})
        pipeline._generate_with_fallback(shoot, GenerationRequest(prompt="p", Apparel_png=b"", quality="high"))
        assert seen[-1] == (route_name or "final", expected)


# ---------------------------------------------------------------- what is sent to the provider


def png_of(size, colour=(30, 60, 200)) -> bytes:
    buf = __import__("io").BytesIO()
    Image.new("RGB", size, colour).save(buf, "PNG")
    return buf.getvalue()


def test_provider_image_passes_small_png_through_and_converts_the_rest():
    small = png_of((800, 1000))
    assert imaging.provider_image(small, 2048, "png") == (small, "image/png")  # byte-identical: the old behaviour
    data, mime = imaging.provider_image(png_of((1600, 2000)), 1024, "jpeg")
    with Image.open(__import__("io").BytesIO(data)) as img:
        assert (mime, img.format, max(img.size)) == ("image/jpeg", "JPEG", 1024)
    data, mime = imaging.provider_image(png_of((1600, 2000)), 1536, "webp")
    with Image.open(__import__("io").BytesIO(data)) as img:
        assert (mime, img.format, max(img.size)) == ("image/webp", "WEBP", 1536)


def test_brand_model_refs_setting(monkeypatch):
    monkeypatch.setattr(settings, "max_brand_model_refs", 2)
    pngs, labels = pipeline.provider_inputs([b"a", b"b", b"c"], None)
    assert pngs == [b"a", b"b"] and labels.count(pipeline.prompts.BRAND_MODEL) == 2


def test_quality_per_priority(monkeypatch):
    from types import SimpleNamespace

    monkeypatch.setattr(settings, "image_quality", "high")
    monkeypatch.setattr(settings, "image_quality_batch", "medium")
    assert pipeline.quality_for(SimpleNamespace(priority="realtime")) == "high"
    assert pipeline.quality_for(SimpleNamespace(priority="exports")) == "medium"


@pytest.mark.asyncio(loop_scope="session")
async def test_inputs_sent_at_the_configured_size_and_format(client, provider_spy, monkeypatch):
    h = await signup(client, f"inputs-{uuid.uuid4().hex[:6]}@example.com")
    g = await ready_Apparel(client, h)
    presets = {p["slug"]: p for p in (await client.get("/v1/presets", headers=h)).json()}

    # defaults: PNG, nothing re-encoded (every reference within 2048 px is sent as stored)
    s = await one_image_shoot(client, h, g, presets, f"in-a-{uuid.uuid4().hex[:6]}")
    req = provider_spy[-1]
    assert req.reference_mimes and set(req.reference_mimes) == {"image/png"}
    with sync_session() as db:
        t = db.scalar(select(OutputAttempt.timings).where(OutputAttempt.output_id == uuid.UUID(s["outputs"][0]["id"])))
    assert t["input_bytes"] == len(req.Apparel_png) + sum(map(len, req.reference_pngs))
    assert t["input_image_count"] == 1 + len(req.reference_pngs) == len(t["input_image_sizes"])
    assert isinstance(t["input_prep_ms"], int) and t["partials"] == 0 and t["first_visible_ms"] == t["total_ms"]

    monkeypatch.setattr(settings, "provider_reference_format", "jpeg")
    monkeypatch.setattr(settings, "provider_input_max_side", 512)
    monkeypatch.setattr(settings, "provider_product_max_side", 768)
    s = await one_image_shoot(client, h, g, presets, f"in-b-{uuid.uuid4().hex[:6]}")
    req = provider_spy[-1]
    assert set(req.reference_mimes) == {"image/jpeg"}
    with Image.open(__import__("io").BytesIO(req.Apparel_png)) as product:
        assert product.format == "PNG" and max(product.size) <= 768
    for ref in req.reference_pngs:
        with Image.open(__import__("io").BytesIO(ref)) as img:
            assert img.format == "JPEG" and max(img.size) <= 512
    with sync_session() as db:
        meta = db.scalar(select(Output.generation_meta).where(Output.id == uuid.UUID(s["outputs"][0]["id"])))
    assert all(max(wh) <= 768 for wh in meta["input_image_sizes"])  # the sizes actually sent


# ---------------------------------------------------------------- streamed partial frames


def watch_partials(monkeypatch):
    """Record (partial index, the output's preview_key at that moment) for every partial event."""
    seen = []
    real = pipeline.emit

    def spy(shoot_id, **event):
        if "partial" in event:
            with sync_session() as db:
                seen.append(
                    (
                        event["partial"],
                        db.scalar(select(Output.preview_key).where(Output.id == uuid.UUID(event["output_id"]))),
                    )
                )
        real(shoot_id, **event)

    monkeypatch.setattr(pipeline, "emit", spy)
    return seen


def gone(key: str) -> bool:
    try:
        storage.get_bytes(key)
    except Exception:
        return True
    return False


@pytest.mark.asyncio(loop_scope="session")
async def test_partials_show_while_rendering_and_are_replaced(client, monkeypatch):
    monkeypatch.setattr(settings, "provider_partial_images", 2)
    fixed_scores(monkeypatch, 0.9)  # one try (a retry streams its own partials too)
    seen = watch_partials(monkeypatch)
    h = await signup(client, f"stream-{uuid.uuid4().hex[:6]}@example.com")
    g = await ready_Apparel(client, h)
    presets = {p["slug"]: p for p in (await client.get("/v1/presets", headers=h)).json()}
    s = await one_image_shoot(client, h, g, presets, f"st-{uuid.uuid4().hex[:6]}")
    assert [i for i, _ in seen] == [0, 1] and all(k and "/previews/" in k for _, k in seen)
    with sync_session() as db:
        out = db.get(Output, uuid.UUID(s["outputs"][0]["id"]))
        t = db.scalar(select(OutputAttempt.timings).where(OutputAttempt.output_id == out.id))
    assert out.status in ("ready", "needs_review") and out.preview_key not in {k for _, k in seen}
    assert all(gone(k) for _, k in seen)  # the frames are deleted once the finished preview replaced them
    assert t["partials"] == 2 and t["first_visible_ms"] <= t["total_ms"]


@pytest.mark.asyncio(loop_scope="session")
async def test_failed_try_never_leaves_a_partial_frame(client, monkeypatch):
    monkeypatch.setattr(settings, "provider_partial_images", 1)
    seen = watch_partials(monkeypatch)

    def broken(*a, **k):
        raise RuntimeError("qa crashed")

    monkeypatch.setattr(qa, "score", broken)
    h = await signup(client, f"streamfail-{uuid.uuid4().hex[:6]}@example.com")
    g = await ready_Apparel(client, h)
    presets = {p["slug"]: p for p in (await client.get("/v1/presets", headers=h)).json()}
    s = await one_image_shoot(client, h, g, presets, f"sf-{uuid.uuid4().hex[:6]}")
    with sync_session() as db:
        out = db.get(Output, uuid.UUID(s["outputs"][0]["id"]))
    assert seen and out.status == "failed" and out.preview_key is None  # back to what it had: nothing
    assert all(gone(k) for _, k in seen)


def test_openai_stream_parsing(monkeypatch):
    """images.edit(stream=True): partial frames go to on_partial in order, the completed event is the image,
    file names and mime types agree."""
    import base64
    from types import SimpleNamespace

    from app.ai.providers.base import GenerationRequest
    from app.ai.providers.openai_provider import OpenAIImageProvider

    final, frame = png_of((64, 96)), png_of((32, 48), (200, 0, 0))
    usage = SimpleNamespace(input_tokens=3000, output_tokens=1500,
                            input_tokens_details=SimpleNamespace(text_tokens=1000, image_tokens=2000))  # fmt: skip
    calls = []

    def edit(**kw):
        calls.append(kw)
        if not kw.get("stream"):
            return SimpleNamespace(data=[SimpleNamespace(b64_json=base64.b64encode(final).decode())], usage=usage)
        b64 = base64.b64encode(frame).decode()
        return iter([
            SimpleNamespace(type="image_edit.partial_image", partial_image_index=0, b64_json=b64),
            SimpleNamespace(type="image_edit.partial_image", partial_image_index=1, b64_json=b64),
            SimpleNamespace(type="image_edit.completed", b64_json=base64.b64encode(final).decode(), usage=usage),
        ])  # fmt: skip

    provider = OpenAIImageProvider.__new__(OpenAIImageProvider)
    provider.client = SimpleNamespace(images=SimpleNamespace(edit=edit))
    req = GenerationRequest(prompt="p", Apparel_png=b"P", reference_pngs=[b"A", b"B"],
                            reference_mimes=["image/jpeg", "image/webp"], model="m", partial_images=2)  # fmt: skip
    got = []
    result = provider.generate_stream(req, lambda i, png: got.append((i, png)))
    assert [i for i, _ in got] == [0, 1] and got[0][1] == frame and result.image_png == final
    assert result.first_partial_ms is not None and result.tokens_in == 3000 and result.cost_usd > 0
    assert calls[-1]["stream"] is True and calls[-1]["partial_images"] == 2
    assert [(n, m) for n, _, m in calls[-1]["image"]] == [
        ("Apparel.png", "image/png"),
        ("reference-0.jpg", "image/jpeg"),
        ("reference-1.webp", "image/webp"),
    ]
    # no partials requested: the plain (non-streaming) call, exactly as before
    result = provider.generate_stream(GenerationRequest(prompt="p", Apparel_png=b"P", model="m"), lambda *a: None)
    assert "stream" not in calls[-1] and result.image_png == final and result.first_partial_ms is None
