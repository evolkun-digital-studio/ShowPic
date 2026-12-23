"""Colour-grade measurement (imaging.grade_stats / luma_histogram) and qa.style_match, measured on the background."""

import io

import numpy as np
import pytest
from PIL import Image

from app.ai import imaging, qa
from app.core.config import settings


def solid(rgb, size=(256, 384)) -> Image.Image:
    return Image.new("RGB", size, rgb)


def png(img: Image.Image) -> bytes:
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


def scene(bg_rgb, garment_rgb, size=(256, 384)) -> tuple[Image.Image, np.ndarray]:
    """A flat background with a garment rectangle in the middle, and that rectangle as the garment mask."""
    arr = np.zeros((size[1], size[0], 3), dtype=np.uint8)
    arr[:] = bg_rgb
    mask = np.zeros((size[1], size[0]), dtype=bool)
    mask[size[1] // 4 : 3 * size[1] // 4, size[0] // 4 : 3 * size[0] // 4] = True
    arr[mask] = garment_rgb
    return Image.fromarray(arr), mask


def test_grade_stats_measures_warmth_saturation_and_contrast():
    warm = imaging.grade_stats(solid((220, 170, 110)))
    cool = imaging.grade_stats(solid((110, 160, 220)))
    grey = imaging.grade_stats(solid((128, 128, 128)))
    assert warm["warmth_b"] > 20 > -20 > cool["warmth_b"]
    assert grey["mean_saturation"] < 1 < warm["mean_saturation"]
    assert grey["contrast"] < 1  # a flat image has no contrast
    ramp = Image.fromarray(np.tile(np.linspace(0, 255, 256, dtype=np.uint8), (384, 1))).convert("RGB")
    stats = imaging.grade_stats(ramp)
    assert stats["black_point"] < 10 and stats["white_point"] > 90 and stats["contrast"] > 80


def test_grade_stats_vignette_ratio():
    h, w = 384, 256
    yy, xx = np.mgrid[0:h, 0:w]
    r = np.hypot((yy - h / 2) / (h / 2), (xx - w / 2) / (w / 2))
    vignetted = Image.fromarray((np.clip(1.1 - 0.6 * r, 0, 1) * 220).astype(np.uint8)).convert("RGB")
    assert imaging.grade_stats(vignetted)["vignette_ratio"] > 1.3
    assert imaging.grade_stats(solid((150, 150, 150)))["vignette_ratio"] == pytest.approx(1.0, abs=0.01)


def test_luma_histogram_is_normalised_and_masked():
    img, mask = scene((20, 20, 20), (240, 240, 240))
    full = imaging.luma_histogram(img)
    assert len(full) == imaging.LUMA_BINS and sum(full) == pytest.approx(1.0, abs=1e-4)
    only_bg = imaging.luma_histogram(img, ~mask)
    assert only_bg[-1] == 0 and max(only_bg) == pytest.approx(1.0, abs=1e-4)  # the bright garment is excluded


def test_style_match_identical_is_high_and_different_grade_is_lower():
    ref, ref_mask = scene((200, 150, 90), (30, 30, 120))
    same = qa.style_match(ref, png(ref), ref_mask)
    assert same["style_score"] > 0.95
    other, other_mask = scene((80, 120, 200), (30, 30, 120))
    diff = qa.style_match(other, png(ref), other_mask)
    assert diff["style_score"] < same["style_score"] - 0.2
    assert diff["components"]["grade_warmth"] < 0.5 and "output_grade" in diff and "reference_grade" in diff


def test_style_match_ignores_the_garment(monkeypatch):
    """Only the background counts: recolouring the garment must not move the style score."""
    ref, mask = scene((200, 150, 90), (30, 30, 120))
    monkeypatch.setattr(imaging, "output_Apparel_mask", lambda img, category: (mask, "test"))
    qa._ref_cache.clear()
    blue = qa.style_match(scene((200, 150, 90), (30, 30, 120))[0], png(ref), mask)
    red = qa.style_match(scene((200, 150, 90), (220, 20, 20))[0], png(ref), mask)
    assert red["style_score"] == pytest.approx(blue["style_score"], abs=1e-6)


def test_score_reports_style_without_changing_the_total(monkeypatch):
    ref, mask = scene((200, 150, 90), (30, 30, 120))
    monkeypatch.setattr(imaging, "output_Apparel_mask", lambda img, category: (mask, "test"))
    qa._ref_cache.clear()
    out, _ = scene((80, 120, 200), (30, 30, 120))
    apparel = {"colours": [{"lab": imaging.rgb_to_lab((30, 30, 120))}]}
    sig = imaging.ab_signature(out, mask)
    plain = qa.score(apparel, sig, out)
    styled = qa.score(apparel, sig, out, style_reference_png=png(ref))
    assert plain["style_match"] is None and styled["style_match"]["style_score"] < 1
    assert styled["score"] == styled["garment_score"] == plain["score"]  # QA_STYLE_WEIGHT = 0: reported only

    monkeypatch.setattr(settings, "qa_style_weight", 0.5)
    blended = qa.score(apparel, sig, out, style_reference_png=png(ref))
    expected = 0.5 * blended["garment_score"] + 0.5 * blended["style_match"]["style_score"]
    assert blended["score"] == pytest.approx(expected, abs=1e-3) and blended["score"] < plain["score"]


def test_style_match_failure_never_fails_qa(monkeypatch):
    out, mask = scene((80, 120, 200), (30, 30, 120))
    monkeypatch.setattr(qa, "style_match", lambda *a, **k: 1 / 0)
    report = qa.score({"colours": []}, None, out, style_reference_png=b"not an image")
    assert report["style_match"] is None and 0 <= report["score"] <= 1
