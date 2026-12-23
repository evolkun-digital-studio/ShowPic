"""Output QA on real-looking scenes: lighting-tolerant colour, masked measurement, and no QA-only failures."""

import uuid

import numpy as np
import pytest
from PIL import Image

from tests.conftest import Apparel_photo, signup, upload

pytestmark = pytest.mark.asyncio(loop_scope="session")

SCENE = (768, 1024)  # w, h of the synthetic generated image
BOX = (0.3, 0.25, 0.7, 0.75)  # Apparel region in the scene (x0, y0, x1, y1 as fractions)


def _product(colour=(20, 40, 120)):
    """Product photo, its reference colours and a*b* signature, and the Apparel crop (no background)."""
    from app.ai import imaging

    img = imaging.load(imaging.reencode(Apparel_photo(colour=colour))[0])
    gjson = {"colours": imaging.dominant_colours(img)}
    w, h = img.size
    crop = img.crop((int(w * 0.2), int(h * 0.15), int(w * 0.8), int(h * 0.85)))  # Apparel_photo's rectangle
    return gjson, imaging.ab_signature(img), crop


def _night_scene(Apparel: Image.Image, light: float = 0.85, seed: int = 1) -> Image.Image:
    """Dark noisy street with neon signs, the Apparel (scaled by `light`) in the middle."""
    rng = np.random.default_rng(seed)
    w, h = SCENE
    arr = rng.normal(22, 12, (h, w, 3))
    for (x0, y0, x1, y1), colour in (
        ((0.02, 0.05, 0.22, 0.2), (255, 40, 200)),  # magenta neon
        ((0.78, 0.1, 0.98, 0.3), (0, 220, 255)),  # cyan neon
        ((0.05, 0.8, 0.3, 0.95), (255, 140, 0)),  # orange shop light
        ((0.75, 0.82, 0.95, 0.97), (40, 255, 90)),  # green sign
    ):
        arr[int(y0 * h) : int(y1 * h), int(x0 * w) : int(x1 * w)] = colour
    bx0, by0, bx1, by1 = (int(BOX[0] * w), int(BOX[1] * h), int(BOX[2] * w), int(BOX[3] * h))
    g = np.asarray(Apparel.resize((bx1 - bx0, by1 - by0)), dtype=np.float64) * light
    arr[by0:by1, bx0:bx1] = g + rng.normal(0, 3, g.shape)
    return Image.fromarray(arr.clip(0, 255).astype(np.uint8))


def _known_mask() -> np.ndarray:
    w, h = 256, int(256 * SCENE[1] / SCENE[0])
    mask = np.zeros((h, w), dtype=bool)
    mask[int(BOX[1] * h) : int(BOX[3] * h), int(BOX[0] * w) : int(BOX[2] * w)] = True
    return mask


@pytest.fixture
def known_mask(monkeypatch):
    """Segmentation is tested separately; here the scoring maths gets the exact Apparel region."""
    from app.ai import imaging

    mask = _known_mask()
    monkeypatch.setattr(imaging, "output_Apparel_mask", lambda img, category: (mask, "cloth_seg"))
    return mask


def test_night_scene_matching_Apparel_passes_and_hue_shift_scores_lower(known_mask):
    from app.ai import qa
    from app.ai.providers.mock import _shift_hue

    gjson, sig, crop = _product()
    good = qa.score(gjson, sig, _night_scene(crop), preset_kind="lifestyle", category="shirt")
    bad = qa.score(gjson, sig, _night_scene(_shift_hue(crop, 0.18)), preset_kind="lifestyle", category="shirt")
    assert good["score"] >= 0.75, good
    assert bad["score"] <= good["score"] - 0.2, (good["score"], bad["score"])
    assert good["mask_source"] == "cloth_seg" and 0.1 < good["mask_coverage"] < 0.3
    assert len(good["signature"]) == 64  # still fits the Vector(64) columns


def test_neon_background_does_not_count(known_mask):
    """Same Apparel, very different neon colours around it: the score must not move."""
    from app.ai import qa

    gjson, sig, crop = _product()
    a = qa.score(gjson, sig, _night_scene(crop, seed=1), preset_kind="lifestyle")["score"]
    b = qa.score(gjson, sig, _night_scene(crop, seed=2), preset_kind="lifestyle")["score"]
    assert abs(a - b) < 0.03


def test_black_Apparel_in_darker_light_passes(known_mask):
    from app.ai import imaging, qa
    from app.core.config import settings

    gjson, sig, crop = _product(colour=(25, 25, 28))
    light = 0.55
    ref_l = imaging.rgb_to_lab((25, 25, 28))[0]
    dark_l = imaging.rgb_to_lab(tuple(int(c * light) for c in (25, 25, 28)))[0]
    assert dark_l <= ref_l * 0.6  # lightness reduced by at least 40%
    report = qa.score(gjson, sig, _night_scene(crop, light=light), preset_kind="lifestyle", category="jacket")
    assert report["score"] >= settings.qa_pass_threshold, report


def test_black_Apparel_rendered_white_fails_colour(known_mask):
    """Neutral Apparels are judged mainly on staying neutral, but black must not pass as white."""
    from app.ai import qa

    gjson, sig, _ = _product(colour=(25, 25, 28))
    _, _, white = _product(colour=(240, 240, 240))
    report = qa.score(gjson, sig, _night_scene(white, light=1.0), preset_kind="lifestyle")
    assert report["components"]["colour"] == 0.0, report


def test_weighted_delta_e_downweights_lightness():
    from app.ai import qa

    assert qa.weighted_delta_e([50, 20, -40], [30, 20, -40]) == pytest.approx(7.0)  # 20 L -> 0.35 * 20
    assert qa.weighted_delta_e([50, 20, -40], [50, 40, -40]) == pytest.approx(20.0)


def test_output_Apparel_mask_falls_back_without_clothing():
    """Real rembg model (baked into the image): a flat image has no clothing, so the baseline mask is used."""
    pytest.importorskip("rembg")
    from app.ai import imaging

    mask, source = imaging.output_Apparel_mask(Image.new("RGB", (512, 768), (128, 128, 128)), "jacket")
    assert source == "fallback" and mask.shape == (384, 256)


def test_qa_status_never_fails(monkeypatch):
    from app.core.config import settings
    from app.workers import pipeline

    monkeypatch.setattr(settings, "qa_pass_threshold", 0.80)  # code defaults, independent of a local .env
    monkeypatch.setattr(settings, "qa_review_threshold", 0.65)

    for s in (0.0, 0.1, 0.4, 0.64, 0.7, 0.79):
        assert pipeline.qa_status(s) == "needs_review"
    assert pipeline.qa_status(0.95) == "ready"
    low = pipeline.qa_details({"score": 0.3, "signature": [0.0]})
    assert low["low_confidence"] is True and "signature" not in low
    assert "low_confidence" not in pipeline.qa_details({"score": 0.7, "signature": [0.0]})


async def test_fidelity_failure_reasons_require_real_scores_and_thresholds(monkeypatch):
    from app.ai.fidelity.reasons import failure_reasons
    from app.core.config import settings
    from app.workers import pipeline

    monkeypatch.setattr(settings, "qa_pass_threshold", 0.8)
    report = {"score": 0.45, "components": {"colour": 0.0, "palette": 0.8}}
    assert failure_reasons(report, pass_threshold=0.8) == ["COLOR_MISMATCH", "FIDELITY_SCORE_LOW"]
    assert pipeline.qa_details(report)["failure_reasons"] == ["COLOR_MISMATCH", "FIDELITY_SCORE_LOW"]
    assert failure_reasons({"score": 0.9, "components": {"colour": 0.9}}, pass_threshold=0.8,
                           identity_score=0.2, semantic_score=0.3) == []
    assert failure_reasons({"score": 0.9, "components": {"colour": 0.9}}, pass_threshold=0.8,
                           identity_score=0.2, identity_threshold=0.5,
                           semantic_score=0.3, semantic_threshold=0.6) == [
                               "GARMENT_IDENTITY_LOW", "SEMANTIC_SIMILARITY_LOW"]


async def test_low_score_shoot_keeps_images_reviewable(client, monkeypatch):
    """End to end: even when QA scores every image terribly, nothing is 'failed' and Keep still works."""
    from app.ai import qa
    from app.core.config import settings

    monkeypatch.setattr(settings, "qa_review_threshold", 0.65)  # code default, independent of a local .env

    calls = 0

    def terrible(*args, **kwargs):
        nonlocal calls
        calls += 1
        return {
            "score": 0.12 if calls % 2 else 0.3,
            "components": {"colour": 0.0, "palette": 0.3},
            "delta_e": 60.0,
            "output_colours": [],
            "signature": [0.0] * 64,
            "mask_source": "cloth_seg",
            "mask_coverage": 0.2,
        }

    monkeypatch.setattr(qa, "score", terrible)
    h = await signup(client, f"lowqa-{uuid.uuid4().hex[:6]}@example.com")
    key = await upload(client, h, Apparel_photo())
    r = await client.post(
        "/v1/Apparels", headers=h, json={"name": "Jacket", "category": "jacket", "source_keys": [key]}
    )
    gid = r.json()["id"]
    night = next(p for p in (await client.get("/v1/presets", headers=h)).json() if p["slug"] == "urban-night")
    r = await client.post(
        "/v1/shoots",
        headers={**h, "Idempotency-Key": "low-qa-shoot-1"},
        json={"Apparel_id": gid, "preset_id": night["id"], "num_images": 2},
    )
    assert r.status_code == 201, r.text
    s = (await client.get(f"/v1/shoots/{r.json()['id']}", headers=h)).json()
    assert s["status"] == "done", s
    assert all(o["status"] == "needs_review" for o in s["outputs"]), s["outputs"]
    assert all(o["qa_details"]["low_confidence"] for o in s["outputs"])
    assert all(o["qa_details"]["attempts"] == 2 for o in s["outputs"])
    assert all(o["qa_details"]["selected_attempt"] == 2 and o["qa_score"] == 0.3 for o in s["outputs"])
    assert all(len(o["qa_details"]["candidate_attempts"]) == 2 for o in s["outputs"])
    assert all(all(c["failure_reasons"] == ["COLOR_MISMATCH", "FIDELITY_SCORE_LOW"]
                   for c in o["qa_details"]["candidate_attempts"]) for o in s["outputs"])
    r = await client.post(f"/v1/shoots/{s['id']}/outputs/{s['outputs'][0]['id']}/keep", headers=h)
    assert r.status_code == 200 and r.json()["kept"]
