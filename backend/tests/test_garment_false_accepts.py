"""Wrong garments the measured checks used to accept (found in review, 2026-12-26). Synthetic pixels on a library photo;
the clothing segmentation is replaced by the true outline, so no model or provider runs."""

import numpy as np
import pytest
from PIL import Image, ImageFilter

from app.ai import imaging, style_library
from app.contracts.quality import QAVerdict
from app.locked import regions
from app.quality import checks

TAN = (150, 95, 60)


def _verdict(sleeve, ends):
    return checks.sleeve_checks([checks.ArmReading("frame_left", 1.0, ends, 0.0, 0.0, False)], sleeve)[0].verdict


@pytest.mark.parametrize(
    "sleeve,ends", [("sleeveless", 0.26), ("cap", 0.42), ("short", 0.69), ("elbow", 0.8), ("three_quarter", 0.54)]
)
def test_another_sleeve_class_is_not_accepted(sleeve, ends):
    assert _verdict(sleeve, ends) == QAVerdict.FAIL


@pytest.mark.parametrize("sleeve,ends", [("sleeveless", 0.0), ("short", 0.36), ("short", 0.55), ("full", 0.95)])
def test_natural_variation_is_accepted(sleeve, ends):
    assert _verdict(sleeve, ends) == QAVerdict.PASS


def test_a_colour_the_product_does_not_have_is_not_accepted():
    brown, green = np.float32([20, 14, 10]), np.float32([45, -40, 30])
    assert checks.colour_check([(brown, 1.0)], [(green, 0.7), (brown, 0.3)]).code == checks.COLOUR_MISMATCH


@pytest.mark.parametrize("full,verdict", [(True, QAVerdict.PASS), (False, QAVerdict.FAIL)])
def test_bare_arms_are_not_read_as_tan_sleeves(monkeypatch, full, verdict):
    """A tan jacket on tan skin: arms the provider redrew a little darker have the garment's own colour."""
    photo, body = imaging.load(style_library.library_png("fence")), regions.load_body("fence")
    pixels = np.asarray(photo).astype(float)
    shade = np.asarray(photo.convert("L").filter(ImageFilter.GaussianBlur(10))).astype(float)[..., None]
    forearms, area = np.zeros_like(body.upper), body.upper.copy()
    for limb in body.arms:
        forearms |= regions.sweep(body.size, limb, 0.45, 1.0)
        area |= regions.sweep(body.size, limb, 0.15, 1.0 if full else 0.42, 1.2)
    pixels[forearms & body.person & ~body.upper & ~body.hands] *= 0.7
    area &= ~(body.head | body.hands | body.occluder | body.upper_occluder)
    out = np.where(area[..., None], np.array(TAN) * (0.75 + shade / 510), pixels).clip(0, 255).astype(np.uint8)
    none = np.zeros_like(area)
    monkeypatch.setattr(imaging, "cloth_masks", lambda _img: {"upper": area, "lower": none, "full": none})
    product = checks.read_product(Image.new("RGB", (900, 1200), TAN), np.ones((1200, 900), bool), {})
    meta = {"confirmed": {"sleeve_length": "full"}}
    got = checks.evaluate(Image.fromarray(out), photo, body, "upper", meta, product)
    assert got.checks[0].name == "garment_sleeve_length" and got.checks[0].verdict == verdict
