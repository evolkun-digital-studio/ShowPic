"""The strip itself (cleaner.strip_image_metadata + /api/clean): GPS, camera and author tags never survive, the
resolution never changes, and every tag left is on an explicit allowlist.

Skips cleanly when exiftool is not installed (run inside the service image, see README)."""

import io
import json
import os
import shutil
import subprocess
import sys

import pytest
from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("CLEANER_TOKEN", "test-token-0123456789abcdef")

pytestmark = pytest.mark.skipif(shutil.which("exiftool") is None, reason="exiftool is not installed")

# exiftool groups that describe the file on disk or exiftool itself, not metadata stored in the image
FILE_GROUPS = ("System:", "File:", "ExifTool:", "Composite:")
ALLOWED = {
    # intended: the AI provenance label written by /api/clean (ai_label=iptc)
    "XMP-iptcExt:DigitalSourceType",
    # intended: copied back by strip_image_metadata so the image looks identical (-Orientation -ColorSpace)
    "IFD0:Orientation",
    "ExifIFD:ColorSpace",
    # structural: exiftool must write these whenever it writes an EXIF / XMP block (no information about anyone)
    "ExifIFD:ExifVersion",
    "ExifIFD:ComponentsConfiguration",
    "IFD0:YCbCrPositioning",
    "XMP-x:XMPToolkit",
}
ALLOWED_GROUPS = (
    "PNG:",  # the PNG header (width, height, bit depth, colour type, ...): structure, not metadata
    "JFIF:",  # the JPEG JFIF header (version, pixel aspect): structure, not metadata
    "RIFF:",  # the WebP container header (dimensions, VP8 version, scale, feature flags): structure, not metadata
    "ICC_Profile:",  # intended: the colour profile is kept (-ICC_Profile) so colours render the same
    "ICC-header:",
    "ICC-meas:",
    "ICC-view:",
)
PRIVATE_TAGS = [
    "-GPSLatitude=51.5", "-GPSLatitudeRef=N", "-GPSLongitude=0.12", "-GPSLongitudeRef=W", "-GPSAltitude=35",
    "-Make=Canon", "-Model=EOS R5", "-LensModel=RF 50mm F1.2", "-SerialNumber=0123456789",
    "-Artist=Jane Doe", "-Copyright=Jane Doe 2026", "-XPComment=private note", "-XPAuthor=Jane Doe",
    "-Software=Lightroom", "-DateTimeOriginal=2026:01:02 03:04:05", "-ImageDescription=client shoot",
    "-XMP-dc:Creator=Jane Doe", "-XMP-dc:Rights=All rights reserved", "-IPTC:By-line=Jane Doe",
    "-IPTC:City=London", "-Orientation#=1",
]  # fmt: skip
PRIVATE_NAMES = ("GPS", "Make", "Model", "Lens", "Serial", "Artist", "Copyright", "XPComment", "XPAuthor", "Software",
                 "DateTimeOriginal", "ImageDescription", "Creator", "Rights", "By-line", "City")  # fmt: skip
AI_TYPE = "http://cv.iptc.org/newscodes/digitalsourcetype/trainedAlgorithmicMedia"


def exif(path) -> dict:
    out = subprocess.run(["exiftool", "-j", "-G1", "-a", str(path)], capture_output=True, text=True, check=True)
    return {k: v for k, v in json.loads(out.stdout)[0].items() if k != "SourceFile"}


def metadata(path) -> dict:
    return {k: v for k, v in exif(path).items() if not k.startswith(FILE_GROUPS)}


def tagged_image(tmp_path, ext: str, size=(641, 427)):
    path = tmp_path / f"photo.{ext}"
    Image.new("RGB", size, (200, 30, 60)).save(path)
    subprocess.run(["exiftool", "-overwrite_original", *PRIVATE_TAGS, str(path)], check=True, capture_output=True)
    before = metadata(path)
    assert any(k.startswith("GPS:") for k in before) and any("Artist" in k for k in before)  # the fixture is tagged
    return path


def assert_clean(path, size):
    left = metadata(path)
    leaked = [k for k in left if any(name.lower() in k.split(":", 1)[1].lower() for name in PRIVATE_NAMES)]
    assert not leaked, f"private tags survived: {leaked}"
    unexpected = [k for k in left if k not in ALLOWED and not k.startswith(ALLOWED_GROUPS)]
    assert not unexpected, f"tags outside the allowlist survived: {unexpected}"
    with Image.open(path) as im:
        assert im.size == size


@pytest.mark.parametrize("ext", ["jpg", "png"])
def test_strip_removes_private_tags_and_keeps_resolution(tmp_path, ext):
    from cleaner import strip_image_metadata

    path = tagged_image(tmp_path, ext)
    strip_image_metadata(str(path))
    assert_clean(path, (641, 427))
    assert "XMP-iptcExt:DigitalSourceType" not in metadata(path)  # the strip alone adds no label


@pytest.mark.parametrize("ext", ["jpg", "png", "webp"])
def test_api_clean_leaves_only_the_allowlist_and_the_ai_label(tmp_path, ext):
    import app as cleaner_app

    path = tagged_image(tmp_path, ext, size=(803, 519))
    cleaner_app.app.config["TESTING"] = True
    with cleaner_app.app.test_client() as c:
        r = c.post(
            "/api/clean",
            headers={"X-Cleaner-Token": os.environ["CLEANER_TOKEN"]},
            data={"file": (io.BytesIO(path.read_bytes()), f"x.{ext}"), "ai_label": "iptc"},
            content_type="multipart/form-data",
        )
    assert r.status_code == 200, r.get_json()
    out = tmp_path / f"clean.{ext}"
    out.write_bytes(r.data)
    assert_clean(out, (803, 519))
    assert metadata(out)["XMP-iptcExt:DigitalSourceType"] == AI_TYPE
    assert (r.headers["X-Width"], r.headers["X-Height"]) == ("803", "519")


def test_exiftool_startup_check_is_recorded():
    import app as cleaner_app

    assert cleaner_app.EXIFTOOL_VERSION  # exiftool -ver succeeded at import (else the service logs CRITICAL)


def test_provenance_guard_matches_real_c2pa_keys():
    """Key names exiftool -G1 reported for a real gpt-image-2.6 output (C2PA manifest in a PNG JUMBF box)."""
    import app as cleaner_app

    real = ["JUMBF:JUMDLabel", "JUMBF:ActionsDigitalSourceType", "CBOR:Claim_Generator_InfoName",
            "Jpeg2000:C2PAIconSalt", "Jpeg2000:C2PAHashDataSalt"]  # fmt: skip
    assert all(cleaner_app._is_provenance(k) for k in real)
    kept = ["PNG:ImageWidth", "XMP-iptcExt:DigitalSourceType", "XMP-x:XMPToolkit", "IFD0:Orientation"]
    assert not any(cleaner_app._is_provenance(k) for k in kept)
