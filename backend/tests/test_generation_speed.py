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


def test_parallel_images_per_priority(monkeypatch):
    """run_shoot sizes its thread pool from the shoot's priority."""
    from app.workers import tasks

    seen = []

    class Pool:
        def __init__(self, max_workers, thread_name_prefix):
            seen.append(max_workers)

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def map(self, fn, items):
            return []

    monkeypatch.setattr(tasks, "ThreadPoolExecutor", Pool)
    monkeypatch.setattr(settings, "shoot_parallel_images", 3)
    monkeypatch.setattr(settings, "shoot_parallel_images_batch", 6)
    monkeypatch.setattr(tasks.pipeline, "claim_shoot", lambda sid: True)
    monkeypatch.setattr(tasks.pipeline, "emit", lambda *a, **k: None)
    monkeypatch.setattr(tasks.pipeline, "finish_shoot", lambda sid: "done")

    class Db:
        def __init__(self, params):
            self.params = params

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def scalars(self, q):
            return type("R", (), {"all": lambda _: [uuid.uuid4() for _ in range(8)]})()

        def scalar(self, q):
            return self.params

    for params, expected in (({"priority": "batch"}, 6), ({"priority": "realtime"}, 3), ({}, 3)):
        monkeypatch.setattr(tasks, "sync_session", lambda p=params: Db(p))
        tasks.run_shoot.run(str(uuid.uuid4()))
        assert seen[-1] == expected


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
    key = f"test/{uuid.uuid4()}/clean.png"
    buf = __import__("io").BytesIO()
    Image.fromarray(np.full((64, 48, 3), (30, 60, 200), dtype=np.uint8)).save(buf, "PNG")
    storage.put_bytes(key, buf.getvalue(), "image/png")
    fetches = []
    real = storage.get_bytes
    monkeypatch.setattr(storage, "get_bytes", lambda k: fetches.append(k) or real(k))
    first = pipeline.apparel_inputs(key)
    assert pipeline.apparel_inputs(key) is first and fetches == [key]
    assert first[1] == pipeline.Apparel_reference_signature(buf.getvalue())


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
