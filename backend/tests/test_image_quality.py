"""Image dimensions, colour profile, export format/quality and resizing from provider canvas to download.

Regression checks for the 2026-12-28 export-quality pass: the lossless master is kept at the library photograph's
size; the JPEG export is one high-quality 4:4:4 encode of it (never a JPEG of a JPEG, never resized); the kept
display copy keeps full chroma and is never enlarged; the provider canvas never stretches the master, and the
opt-in native canvas sends and takes back the master without any resampling.
"""

import io

import numpy as np
import pytest
from PIL import Image, JpegImagePlugin

from app.ai import colour, export, protection
from app.core import storage
from app.locked import canvas
from tests.test_cleaning import db_output, keep, make_shoot

STD_LUMA = [16, 11, 10, 16, 24, 40, 51, 61, 12, 12, 14, 19, 26, 58, 60, 55, 14, 13, 16, 24, 40, 57, 69, 56, 14, 17, 22,
            29, 51, 87, 80, 62, 18, 22, 37, 56, 68, 109, 103, 77, 24, 35, 55, 64, 81, 104, 113, 92, 49, 64, 78, 87, 103,
            121, 120, 101, 72, 92, 95, 98, 112, 100, 103, 99]  # fmt: skip  (ITU-T T.81 Annex K luminance table)


def jpeg_quality(im: Image.Image) -> int:
    """The IJG quality a JPEG was saved at, read back from its luminance quantisation table."""
    t = np.array(im.quantization[0], float)
    s = float(np.mean(t / np.array(STD_LUMA)) * 100)
    return round(100 - s / 2) if s <= 100 else round(5000 / s)


def png(img: Image.Image, **kw) -> bytes:
    buf = io.BytesIO()
    img.save(buf, "PNG", icc_profile=colour.srgb_icc(), **kw)
    return buf.getvalue()


def master_like(size=(1200, 1800)) -> Image.Image:
    """A photo-like master: a coloured 'logo' with hard edges on fabric-like texture."""
    rng = np.random.default_rng(3)
    w, h = size
    a = np.clip(rng.normal(180, 12, (h, w, 3)), 0, 255).astype(np.uint8)
    a[h // 3 : h // 3 + 120, w // 3 : w // 3 + 200] = (200, 30, 40)  # red patch
    a[h // 3 + 40 : h // 3 + 80, w // 3 + 20 : w // 3 + 180] = (250, 250, 250)  # white lettering bar on it
    return Image.fromarray(a, "RGB")


# ---------------------------------------------------------------- JPEG export


def test_jpeg_export_is_one_full_size_high_quality_444_encode_of_the_master():
    m = master_like()
    out = export.jpeg_export(png(m))
    with Image.open(io.BytesIO(out)) as im:
        assert im.format == "JPEG" and im.size == m.size and im.mode == "RGB"  # never resized
        assert JpegImagePlugin.get_sampling(im) == 0  # 4:4:4: full colour resolution at logo edges
        assert jpeg_quality(im) >= export.EXPORT_JPEG_QUALITY - 1
        assert im.info.get("icc_profile") == colour.srgb_icc()
        assert "exif" not in im.info and "xmp" not in im.info
        got = np.asarray(im, np.float32)
    ref = np.asarray(m, np.float32)
    patch = (slice(600 + 5, 600 + 35), slice(400 + 5, 400 + 195))  # inside the red, away from edges
    assert np.abs(got[patch].mean(axis=(0, 1)) - ref[patch].mean(axis=(0, 1))).max() < 2  # colour unchanged


@pytest.mark.parametrize("fmt", ["JPEG", "WEBP"])
def test_jpeg_export_refuses_an_already_lossy_image(fmt):
    buf = io.BytesIO()
    master_like((64, 64)).save(buf, fmt, quality=90)
    with pytest.raises(export.NotLossless):
        export.jpeg_export(buf.getvalue())  # no second lossy generation


def test_jpeg_export_converts_a_wide_gamut_master_to_srgb_not_reads_it_as_srgb():
    from tests.test_colour_face_refresh import DISPLAY_P3, icc_profile

    p3 = icc_profile(DISPLAY_P3, name="Display P3")
    buf = io.BytesIO()
    Image.new("RGB", (32, 32), (255, 0, 0)).save(buf, "PNG", icc_profile=p3)
    with Image.open(io.BytesIO(export.jpeg_export(buf.getvalue()))) as im:
        assert im.info.get("icc_profile") == colour.srgb_icc()
        r, g, b = im.getpixel((16, 16))
    assert r > 240 and g < 40 and b < 40  # still red, converted (P3 red is outside sRGB: clipped, not shifted hue)


# ---------------------------------------------------------------- on-screen renditions


def test_display_copy_keeps_full_chroma_and_is_never_enlarged():
    small = master_like((800, 1000))
    data, mime, ext = protection.render_display(png(small))
    with Image.open(io.BytesIO(data)) as im:
        assert (mime, ext, im.format) == ("image/jpeg", ".jpg", "JPEG")
        assert im.size == small.size  # below DISPLAY_MAX_SIDE: shown at its own size, not scaled up
        assert JpegImagePlugin.get_sampling(im) == 0
        assert jpeg_quality(im) >= protection.DISPLAY_QUALITY - 1
        assert im.info.get("icc_profile") == colour.srgb_icc()


def test_display_copy_of_a_large_master_is_downscaled_with_its_aspect_ratio():
    from app.core.config import settings

    big = master_like((1440, 1920))
    data, _, _ = protection.render_display(png(big))
    with Image.open(io.BytesIO(data)) as im:
        assert max(im.size) == settings.display_max_side
        assert abs(im.size[0] / im.size[1] - 1440 / 1920) < 0.002


# ---------------------------------------------------------------- provider canvas


@pytest.mark.parametrize("size", [(1200, 1800), (1440, 1920), (1080, 1440), (864, 1200), (1600, 1600)])
def test_standard_canvas_round_trip_keeps_the_master_size_and_aspect(size):
    p = canvas.place(size)
    assert p.canvas_size in canvas.PROVIDER_SIZES
    bw, bh = p.box[2] - p.box[0], p.box[3] - p.box[1]
    assert abs(bw / bh - size[0] / size[1]) < 0.002  # uniform scale: never stretched
    back = canvas.from_canvas(canvas.to_canvas(master_like(size), p), p)
    assert back.size == size


@pytest.mark.parametrize("size", [(1200, 1800), (1440, 1920), (1080, 1440)])
def test_native_canvas_sends_and_takes_back_the_master_without_resampling(size):
    p = canvas.place(size, "native")
    cw, ch = p.canvas_size
    assert cw % 16 == 0 and ch % 16 == 0 and cw >= size[0] and ch >= size[1]
    assert (p.box[2] - p.box[0], p.box[3] - p.box[1]) == size  # scale 1: no downscale on the way out
    m = master_like(size)
    back = canvas.from_canvas(canvas.to_canvas(m, p), p)
    assert np.array_equal(np.asarray(back), np.asarray(m))  # and none on the way back


def test_native_canvas_falls_back_where_standard_loses_nothing_or_the_provider_would_refuse():
    # smaller than the standard canvas: standard renders more pixels and scales down - keep it
    assert canvas.place((864, 1200), "native").canvas_size in canvas.PROVIDER_SIZES
    # above the non-experimental pixel limit
    assert canvas.place((3000, 4000), "native").canvas_size in canvas.PROVIDER_SIZES
    # aspect beyond 3:1
    assert canvas.place((3200, 900), "native").canvas_size in canvas.PROVIDER_SIZES


def test_plan_records_how_much_the_provider_render_is_scaled():
    from app.ai import style_library
    from app.locked import engine

    lp = engine.plan(style_library.get_entry("ledge_seated"), "top", {}, b"g")
    assert lp.meta["canvas_mode"] == "standard" and lp.meta["provider_scale"] == pytest.approx(1024 / 1440, abs=0.002)


# ---------------------------------------------------------------- download endpoint


@pytest.mark.asyncio(loop_scope="session")
async def test_download_serves_the_lossless_master_by_default_and_a_444_jpeg_on_request(client, monkeypatch):
    from app.modules.shoots import cleaning

    calls: list[str] = []

    def fake_clean(data: bytes, filename: str) -> bytes:
        calls.append(filename)
        return data  # same bytes: the cleaner never re-encodes pixels (exiftool / ffmpeg -c copy)

    monkeypatch.setattr(cleaning, "clean_image", fake_clean)
    h, shoot, usable = await make_shoot(client, n=2)
    out = await keep(client, h, shoot, usable[0])
    url = f"/v1/shoots/{shoot['id']}/outputs/{out['id']}/download"
    row = db_output(out["id"])
    with Image.open(io.BytesIO(storage.get_bytes(row.image_key))) as raw:
        raw_size, raw_format = raw.size, raw.format
        raw_px = np.asarray(raw.convert("RGB"))
    assert raw_format == "PNG"  # the stored master is lossless

    r = await client.get(url, headers=h)
    assert r.status_code == 200 and r.headers["content-disposition"].endswith('.png"')
    with Image.open(io.BytesIO(r.content)) as im:
        assert im.format == "PNG" and im.size == raw_size
        assert np.array_equal(np.asarray(im.convert("RGB")), raw_px)  # pixel-identical to the master

    r = await client.get(url, params={"format": "jpeg"}, headers=h)
    assert r.status_code == 200, r.text
    assert r.headers["content-type"] == "image/jpeg" and r.headers["content-disposition"].endswith('.jpg"')
    with Image.open(io.BytesIO(r.content)) as im:
        assert im.format == "JPEG" and im.size == raw_size
        assert JpegImagePlugin.get_sampling(im) == 0 and jpeg_quality(im) >= export.EXPORT_JPEG_QUALITY - 1
        assert im.info.get("icc_profile") == colour.srgb_icc()
    assert calls.count("output.jpg") == 1  # through the cleaner (metadata stripped, AI label added)

    again = await client.get(url, params={"format": "jpeg"}, headers=h)
    assert again.content == r.content and calls.count("output.jpg") == 1  # built once, then served as stored

    bad = await client.get(url, params={"format": "webp"}, headers=h)
    assert bad.status_code == 422
