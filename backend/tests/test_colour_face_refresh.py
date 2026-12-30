"""Colour management (app.ai.colour) and reference-locked face refresh (app.locked prompt / masks / refine / verify).

Wide-gamut test profiles are built here (ICC v2 matrix/TRC), so the tests need no system profiles.
"""

import io
import struct

import numpy as np
import pytest
from PIL import Image

from app.ai import colour, imaging
from app.contracts.quality import QAVerdict
from app.locked import composite, masks, refine, verify

# D50-adapted colorants (as ICC matrix profiles store them)
ADOBE_RGB = ((0.6097, 0.3111, 0.0195), (0.2053, 0.6257, 0.0609), (0.1492, 0.0632, 0.7446))
DISPLAY_P3 = ((0.5151, 0.2412, -0.0011), (0.2920, 0.6922, 0.0419), (0.1571, 0.0666, 0.7841))


def _s15(v: float) -> bytes:
    return struct.pack(">i", round(v * 65536))


def _xyz(x, y, z) -> bytes:
    return b"XYZ " + b"\0" * 4 + _s15(x) + _s15(y) + _s15(z)


def icc_profile(colorants, gamma: float = 2.2, name: str = "Test wide RGB") -> bytes:
    """A minimal ICC v2 RGB matrix/TRC display profile."""
    desc = name.encode() + b"\0"
    tags = [
        (b"desc", b"desc" + b"\0" * 4 + struct.pack(">I", len(desc)) + desc + b"\0" * 12 + b"\0" * 67),
        (b"wtpt", _xyz(0.9642, 1.0, 0.8249)),
        (b"rXYZ", _xyz(*colorants[0])),
        (b"gXYZ", _xyz(*colorants[1])),
        (b"bXYZ", _xyz(*colorants[2])),
    ]
    curve = b"curv" + b"\0" * 4 + struct.pack(">I", 1) + struct.pack(">H", round(gamma * 256)) + b"\0\0"
    tags += [(b"rTRC", curve), (b"gTRC", curve), (b"bTRC", curve)]
    offset = 128 + 4 + 12 * len(tags)
    table, data = b"", b""
    for sig, body in tags:
        while (offset + len(data)) % 4:
            data += b"\0"
        table += sig + struct.pack(">II", offset + len(data), len(body))
        data += body
    body = struct.pack(">I", len(tags)) + table + data
    header = bytearray(128)
    struct.pack_into(">I", header, 0, 128 + len(body))
    header[8:12] = bytes([2, 0x10, 0, 0])
    header[12:16], header[16:20], header[20:24], header[36:40] = b"mntr", b"RGB ", b"XYZ ", b"acsp"
    header[68:80] = _s15(0.9642) + _s15(1.0) + _s15(0.8249)
    return bytes(header) + body


def _jpeg(rgb, icc: bytes | None = None, size=(8, 8)) -> bytes:
    buf = io.BytesIO()
    kw = {"icc_profile": icc} if icc else {}
    Image.new("RGB", size, rgb).save(buf, "JPEG", quality=100, subsampling=0, **kw)
    return buf.getvalue()


# ---------------------------------------------------------------- colour management


def test_untagged_and_srgb_images_are_left_alone():
    assert imaging.load(_jpeg((200, 40, 40))).getpixel((0, 0)) == pytest.approx((200, 40, 40), abs=2)
    tagged = _jpeg((200, 40, 40), colour.srgb_icc())
    assert imaging.load(tagged).getpixel((0, 0)) == pytest.approx((200, 40, 40), abs=2)


@pytest.mark.parametrize("colorants", [ADOBE_RGB, DISPLAY_P3])
def test_wide_gamut_upload_is_converted_not_read_as_srgb(colorants):
    icc = icc_profile(colorants)
    assert not colour.is_srgb(colour.ImageCms.ImageCmsProfile(io.BytesIO(icc)))
    r, g, b = imaging.load(_jpeg((200, 40, 40), icc)).getpixel((0, 0))
    # the same numbers mean a more saturated red in a wide-gamut space: in sRGB red rises, green falls
    assert r > 205 and g < 38


def test_reencode_converts_and_tags_srgb():
    png, img = imaging.reencode(_jpeg((40, 160, 60), icc_profile(ADOBE_RGB)))
    with Image.open(io.BytesIO(png)) as im:
        assert im.info.get("icc_profile") == colour.srgb_icc()
        assert im.getpixel((0, 0)) == img.getpixel((0, 0)) != (40, 160, 60)
    assert colour.describe(colour.srgb_icc())


def test_provider_image_reconverts_a_wide_gamut_png():
    buf = io.BytesIO()
    Image.new("RGB", (8, 8), (200, 40, 40)).save(buf, "PNG", icc_profile=icc_profile(DISPLAY_P3))
    sent, mime = imaging.provider_image(buf.getvalue(), 1024)
    assert mime == "image/png" and sent != buf.getvalue()
    with Image.open(io.BytesIO(sent)) as im:
        assert im.info.get("icc_profile") == colour.srgb_icc() and im.getpixel((0, 0))[0] > 205


def test_alpha_survives_conversion():
    im = Image.new("RGBA", (4, 4), (200, 40, 40, 90))
    im.info["icc_profile"] = icc_profile(DISPLAY_P3)
    out = colour.to_srgb(im)
    assert out.mode == "RGBA" and out.getpixel((0, 0))[3] == 90


# ---------------------------------------------------------------- face mask precedence


def test_face_mask_is_editable_only_with_face_refresh_and_never_under_an_occluder():
    e = np.zeros((10, 10), bool)
    e[6:, :] = True
    protected = np.zeros_like(e)
    protected[:6, :] = True
    face = np.zeros_like(e)
    face[1:4, 3:7] = True
    occ = np.zeros_like(e)
    occ[2, 3] = True  # a hand in front of the face
    b = masks.from_arrays(e, protected, occ, face)
    assert not b.effective_editable()[face].any()
    eff = b.effective_editable(face_refresh=True)
    assert eff[face & ~occ].all() and not eff[2, 3]
    assert not eff[0, 0]  # the rest of the protected area stays locked
    with pytest.raises(masks.MaskError):
        masks.from_arrays(e, protected, None, np.zeros_like(e))


def test_load_bundle_reads_face_png(tmp_path):
    folder = tmp_path / "entry"
    folder.mkdir()
    Image.new("L", (8, 8), 255).save(folder / "editable.png")
    f = Image.new("L", (8, 8), 0)
    f.paste(255, (2, 2, 5, 5))
    f.save(folder / "face.png")
    b = masks.load_bundle("entry", (8, 8), root=tmp_path)
    assert b.face is not None and b.face.sum() == 9


def test_composite_keeps_a_face_without_refresh_and_takes_it_with_refresh():
    master = Image.new("RGB", (20, 20), (120, 90, 70))
    buf = io.BytesIO()
    master.save(buf, "PNG")
    e = np.zeros((20, 20), bool)
    e[12:, :] = True
    face = np.zeros_like(e)
    face[2:8, 6:14] = True
    b = masks.from_arrays(e, ~e, None, face)
    cand = Image.new("RGB", (20, 20), (10, 200, 10))
    kept = composite.composite(buf.getvalue(), cand, b)
    new = composite.composite(buf.getvalue(), cand, b, face_refresh=True)
    assert kept.protected_changed == 0 and new.protected_changed == 0 and new.face_refresh
    with Image.open(io.BytesIO(new.png)) as im:
        assert im.getpixel((10, 5)) == (10, 200, 10) and im.getpixel((1, 1)) == (120, 90, 70)
        assert im.info.get("icc_profile") == colour.srgb_icc()
    with Image.open(io.BytesIO(kept.png)) as im:
        assert im.getpixel((10, 5)) == (120, 90, 70)


# ---------------------------------------------------------------- refine: skin and grain


def _refine(*args, **kw):
    """One finishing step at a time: the reference restore is tested on its own below."""
    return refine.refine(*args, restore_reference=False, **kw)


BODY_SKIN = (198, 140, 110)
PHOTO_FACE = (203, 139, 113)  # the library photo: the face a touch warmer than the arms, as real faces are
PINK_FACE = (214, 138, 128)  # the regenerated face came back pinker and lighter


def _portrait(face_rgb, size=(200, 240)):
    w, h = size
    arr = np.full((h, w, 3), (40, 60, 90), np.uint8)  # blue background, not skin
    arr[130:, 40:160] = BODY_SKIN  # neck / chest / arms
    face = np.zeros((h, w), bool)
    face[30:110, 60:140] = True
    arr[face] = face_rgb
    return Image.fromarray(arr, "RGB"), face


def _ab_gap(img: Image.Image, face: np.ndarray) -> float:
    lab = refine._lab(np.asarray(img, np.float32))
    body = lab[140:, 50:150].reshape(-1, 3).mean(axis=0)
    f = lab[face].mean(axis=0)
    return float(np.linalg.norm(body[1:] - f[1:]))


def test_skin_match_moves_the_new_face_to_the_photo_face_colour():
    master, _ = _portrait(PHOTO_FACE)
    img, face = _portrait(PINK_FACE)
    natural = _ab_gap(master, face)
    out, rep = _refine(master, img, region=None, face_mask=face, face_editable=True, seed=1, grain=False)
    assert rep["skin"]["applied"], rep
    # the face lands near the photograph's own face colour, not flat on the arm colour
    face_lab = lambda im: refine._lab(np.asarray(im, np.float32))[face].mean(axis=0)  # noqa: E731
    assert np.linalg.norm(face_lab(out)[1:] - face_lab(master)[1:]) < 2.0
    assert abs(_ab_gap(out, face) - natural) < 2.0
    assert np.asarray(out)[5, 5].tolist() == [40, 60, 90]  # background untouched

    # a face that already has the photograph's colour is left alone
    same, rep = _refine(master, master, region=None, face_mask=face, face_editable=True, seed=1, grain=False)
    assert rep["skin"]["reason"] == "already_matched" and (np.asarray(same) == np.asarray(master)).all()


def test_skin_match_never_touches_locked_pixels_and_skips_untrusted_samples():
    img, face = _portrait(PINK_FACE)
    region = np.zeros(face.shape, bool)
    region[:, :100] = True  # only the left half of the face may change
    master, _ = _portrait(PHOTO_FACE)
    out, rep = _refine(master, img, region=region, face_mask=face, face_editable=True, seed=1, grain=False)
    a, b = np.asarray(img), np.asarray(out)
    assert (a[~region] == b[~region]).all() and rep["skin"]["applied"]

    green, face = _portrait((120, 200, 90))  # not skin at all: nothing is "corrected"
    out, rep = _refine(green, green, region=None, face_mask=face, face_editable=True, seed=1, grain=False)
    assert not rep["skin"]["applied"] and (np.asarray(out) == np.asarray(green)).all()


def test_skin_match_does_nothing_without_a_face_or_when_the_face_is_locked():
    img, face = _portrait(PINK_FACE)
    _, rep = _refine(img, img, region=None, face_mask=None, face_editable=True, seed=1, grain=False)
    assert rep["skin"] == {"applied": False, "reason": "no_face"}  # flat blocks: the detector finds no face
    _, rep = _refine(img, img, region=None, face_mask=face, face_editable=False, seed=1, grain=False)
    assert rep["skin"]["reason"] == "face_locked"


def test_grain_match_restores_the_photo_noise_deterministically():
    rng = np.random.default_rng(0)
    base = np.full((256, 256, 3), 128, np.float32) + np.linspace(-40, 40, 256)[None, :, None]
    master = Image.fromarray(np.clip(base + rng.normal(0, 6, base.shape[:2])[..., None], 0, 255).astype(np.uint8))
    smooth = Image.fromarray(base.astype(np.uint8))
    out, rep = _refine(master, smooth, region=None, face_mask=None, face_editable=False, seed=7, skin=False)
    g = rep["grain"]
    assert g["applied"] and g["candidate_sigma"] < 1 < g["master_sigma"]
    assert abs(g["result_sigma"] - g["master_sigma"]) < g["master_sigma"] * 0.35
    again, _ = _refine(master, smooth, region=None, face_mask=None, face_editable=False, seed=7, skin=False)
    assert (np.asarray(out) == np.asarray(again)).all()
    same, rep = _refine(master, master, region=None, face_mask=None, face_editable=False, seed=7, skin=False)
    assert not rep["grain"]["applied"] and (np.asarray(same) == np.asarray(master)).all()


# ---------------------------------------------------------------- QA report


def _comp(face_refresh=True, refine_rep=None):
    return composite.CompositeResult(b"", (10, 10), "m", "c", True, 0, 0, None, face_refresh, refine_rep)


def _report(comp, face_refresh):
    return verify.report(comp=comp, expected_master_sha256="a", sent_master_sha256="a", expected_garment_sha256="g",
                         sent_garment_sha256="g", master_size=(10, 10), colour_score=None,
                         face_refresh=face_refresh)  # fmt: skip


def test_face_refresh_report_checks_pose_not_identity():
    rep = _report(_comp(refine_rep={"skin": {"applied": True, "delta_ab_after": 1.2}}), True)
    v = {c.name: c for c in rep.checks}
    assert "identity_pose_unchanged" not in v and v["pose_unchanged"].verdict == QAVerdict.PASS
    assert v["face_refresh"].verdict == QAVerdict.NOT_APPLICABLE and v["face_refresh"].metric == 1.2
    assert not v["face_refresh"].mandatory

    v = {c.name: c for c in _report(_comp(face_refresh=False), True).checks}
    assert "original face was kept" in v["face_refresh"].reason

    v = {c.name: c for c in _report(_comp(face_refresh=False), False).checks}
    assert v["identity_pose_unchanged"].verdict == QAVerdict.PASS and "face_refresh" not in v


def test_a_face_far_from_the_photo_colour_is_left_for_review():
    master, _ = _portrait((240, 175, 120))  # far warmer, beyond MAX_DELTA_AB: not a drift to correct
    img, face = _portrait((200, 140, 175))
    out, rep = _refine(master, img, region=None, face_mask=face, face_editable=True, seed=1, grain=False)
    assert rep["skin"]["reason"] in ("gap_too_large", "face_sample_too_small")
    assert (np.asarray(out) == np.asarray(img)).all()


@pytest.mark.parametrize("entry", ["cafe_doorway", "lift_mirror", "red_studio", "sofa_flash"])
def test_yunet_finds_the_model_face_in_front_view_library_photos(entry):
    from app.ai import style_library

    assert refine.YUNET_MODEL.is_file() and refine._yunet() is not None
    rgb = np.asarray(imaging.load(style_library.library_png(entry)))
    box = refine.detect_face(rgb)
    assert box is not None and box[1] < rgb.shape[0] * 0.5  # a head, in the upper half of the frame


def test_a_face_printed_on_the_old_garment_is_not_the_one_matched():
    from app.ai import style_library

    master = np.asarray(imaging.load(style_library.library_png("street_walk")))
    faces = refine.detect_faces(master)
    assert len(faces) >= 2  # the model's face and the face printed on the T-shirt
    head, printed = min(faces, key=lambda f: f[1]), max(faces, key=lambda f: f[1])
    cand = master.copy()
    x, y, w, h = printed
    cand[y : y + h, x : x + w] = (20, 20, 20)  # the new garment has no print
    region = refine.face_region(cand.astype(np.float32), None, master.astype(np.float32))
    assert region is not None and refine._iou(region.box, head) > 0.5


# ---------------------------------------------------------------- restore: the photo's own colour and detail


def _textured(seed=0, size=(240, 200)):
    rng = np.random.default_rng(seed)
    h, w = size
    base = cv2_blur(rng.uniform(0, 255, (h, w, 3)).astype(np.float32), 3)  # mid-scale structure
    base = (base - base.mean()) * (35 / base.std()) + 128
    return np.clip(base + rng.normal(0, 5, (h, w, 1)), 0, 255).astype(np.float32)  # camera grain


def cv2_blur(a, s):
    import cv2

    return cv2.GaussianBlur(a, (0, 0), s)


def test_restore_brings_back_the_photo_where_nothing_changed_and_keeps_the_edit():
    from app.locked import restore

    master = _textured()
    cand = cv2_blur(master, 1.2)  # the provider's soft redraw of the same scene...
    cand = np.clip((cand - 128) * 1.15 + 128, 0, 255)  # ...in a punchier grade
    cand[60:140, 50:150] = (30, 90, 200)  # the new garment
    out, w, rep = restore.restore(master, cand, np.ones(master.shape[:2], bool))
    assert rep["applied"] and rep["restored_share"] > 0.4
    assert w[100, 100] < 0.05 and np.abs(out[100, 100] - cand[100, 100]).max() < 3  # the edit stays
    corner = (slice(5, 40), slice(160, 195))
    assert np.abs(out[corner] - master[corner]).mean() < 2  # the photo's own pixels (grain included) are back


def test_restore_never_brings_back_an_excluded_face_and_gives_up_on_a_different_image():
    from app.locked import restore

    master = _textured()
    cand = cv2_blur(master, 1.0)
    exclude = np.zeros(master.shape[:2], np.float32)
    exclude[20:80, 60:140] = 1.0
    out, w, _ = restore.restore(master, cand, np.ones(master.shape[:2], bool), exclude)
    assert w[30:70, 70:130].max() == 0 and np.abs(out[50, 100] - master[50, 100]).max() > 0
    other = _textured(seed=5)
    same, w, rep = restore.restore(master, other, np.ones(master.shape[:2], bool))
    assert w.mean() < 0.1


OLD_TEE, NEW_TEE = (205, 196, 170), (205, 196, 152)  # about 7 CIE76 apart: a visibly different garment
TEE = (slice(60, 180), slice(50, 150))


def _finish_tee(cand: np.ndarray, master: np.ndarray, bundle):
    """engine.finish on a provider image (cand, master grid) -> (composite RGB, refine report)."""
    import hashlib

    from app.locked import canvas
    from app.locked import engine as locked_engine

    m_img = Image.fromarray(master.astype(np.uint8), "RGB")
    p = canvas.place(m_img.size)
    buf = io.BytesIO()
    m_img.save(buf, "PNG")
    lp = locked_engine.LockedPlan(
        entry_id="t", slot="upper", master_png=buf.getvalue(), master_size=m_img.size, placement=p, base_png=b"",
        mask_png=None, bundle=bundle, prompt="", garment_sha256=hashlib.sha256(b"g").hexdigest(),
    )  # fmt: skip
    out = io.BytesIO()
    canvas.to_canvas(Image.fromarray(np.clip(cand, 0, 255).astype(np.uint8), "RGB"), p).save(out, "PNG")
    comp = locked_engine.finish(lp, out.getvalue())
    with Image.open(io.BytesIO(comp.png)) as im:
        return np.asarray(im.convert("RGB"), np.float32), comp


def _tee_scene():
    master = _textured()
    master[TEE] = OLD_TEE
    return master


def _tee_colour(img: np.ndarray) -> np.ndarray:
    return img[80:160, 70:130].reshape(-1, 3).mean(axis=0)


def test_finish_with_a_mask_bundle_keeps_the_customer_garment_colour_close_to_the_old_one():
    """Regression (audit 2026-12-28): with an approved bundle the restore ran only inside the editable area, i.e. on
    the new garment, and gave the library garment back wherever the customer's garment was a similar colour (a
    cream tee replaced by an ivory one came back cream). Everything outside the bundle is the master's already."""
    master = _tee_scene()
    cand = master.copy()
    cand[TEE] = NEW_TEE
    editable = np.zeros(master.shape[:2], bool)
    editable[50:190, 40:160] = True
    got, comp = _finish_tee(cand, master, masks.from_arrays(editable))
    assert np.abs(_tee_colour(got) - np.array(NEW_TEE)).max() < 3, _tee_colour(got)  # the customer's colour
    assert comp.protected_changed == 0
    assert comp.refine["restore"] == {"applied": False, "reason": "mask_bundle"}


def test_finish_without_a_mask_bundle_never_restores_over_the_customer_garment():
    """Regression (audit 2026-12-28): without a bundle the grade fit learned the provider's scene grade and applied
    its inverse to the garment too, and the restore then pasted the library garment over it wherever the colours
    came close (an ivory tee on a cream-tee photo came back cream). Nothing tells garment from scene without a
    mask, so the restore is off until a bundle exists; the provider's own scene pixels are kept as they are."""
    master = _tee_scene()
    cand = np.clip((master - 128) * 1.15 + 128, 0, 255)  # the provider's punchier grade of the scene...
    cand[TEE] = NEW_TEE  # ...with the customer's garment, drawn in its true colour
    got, comp = _finish_tee(cand, master, None)
    assert np.abs(_tee_colour(got) - np.array(NEW_TEE)).max() < 3, _tee_colour(got)
    assert comp.refine["restore"] == {"applied": False, "reason": "no_mask_bundle"}
    assert not comp.protected_checked  # and preservation stays unproven (QA: UNKNOWN), not claimed
    from app.locked import canvas

    p = canvas.place((master.shape[1], master.shape[0]))
    sent = Image.fromarray(np.clip(cand, 0, 255).astype(np.uint8), "RGB")
    provider = np.asarray(canvas.from_canvas(canvas.to_canvas(sent, p), p), np.float32)  # the same resampling
    corner = (slice(5, 40), slice(160, 195))
    # trade-off: the scene keeps the provider's grade - no restore, no grade correction. Only zero-mean monochrome
    # film grain (grain match) is added, so the mean colour is the provider's and the pixels are not the master's.
    assert np.abs(got[corner].mean(axis=(0, 1)) - provider[corner].mean(axis=(0, 1))).max() < 1.0
    assert np.abs(got[corner] - master[corner]).mean() > 3.0
    assert comp.refine["grain"]["applied"]  # the grain is still matched to the photograph
