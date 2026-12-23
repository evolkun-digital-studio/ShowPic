"""Internal /api/clean endpoint. Needs exiftool on PATH (run inside the service image, see README)."""

import io
import json
import os
import subprocess
import sys

import pytest
from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ["CLEANER_TOKEN"] = "test-token-0123456789abcdef"

import app as cleaner_app  # noqa: E402

TOKEN = {"X-Cleaner-Token": os.environ["CLEANER_TOKEN"]}
AI_TYPE = "trainedAlgorithmicMedia"
PRIVATE = ("GPS", "Make", "Model", "DateTime", "Software", "Artist")


def exif(path) -> dict:
    out = subprocess.run(["exiftool", "-j", "-G1", "-a", path], capture_output=True, text=True, check=True)
    return json.loads(out.stdout)[0]


@pytest.fixture
def client():
    cleaner_app.app.config["TESTING"] = True
    with cleaner_app.app.test_client() as c:
        yield c


@pytest.fixture
def tagged_jpeg(tmp_path) -> bytes:
    path = str(tmp_path / "photo.jpg")
    Image.new("RGB", (321, 207), (200, 30, 60)).save(path, "JPEG", quality=90)
    subprocess.run(
        [
            "exiftool", "-overwrite_original",
            "-Make=Canon", "-Model=EOS R5", "-Software=Photoshop 99",
            "-DateTimeOriginal=2024:05:01 10:11:12", "-ModifyDate=2024:05:01 10:11:12",
            "-GPSLatitude=48.8584", "-GPSLatitudeRef=N", "-GPSLongitude=2.2945", "-GPSLongitudeRef=E",
            path,
        ],
        check=True, capture_output=True,
    )
    tags = exif(path)
    assert any("GPS" in k for k in tags) and any(k.endswith(":Make") for k in tags)  # the input really is tagged
    with open(path, "rb") as f:
        return f.read()


def post(client, data: bytes, name="photo.jpg", headers=TOKEN, **form):
    return client.post(
        "/api/clean",
        data={"file": (io.BytesIO(data), name), **form},
        headers=headers,
        content_type="multipart/form-data",
    )


def save(tmp_path, data: bytes, name="out.jpg") -> str:
    p = tmp_path / name
    p.write_bytes(data)
    return str(p)


def test_healthz(client):
    r = client.get("/healthz")
    assert r.status_code == 200
    assert r.get_json() == {"ok": True, "exiftool": True}


def test_strips_private_tags_and_adds_iptc_label(client, tagged_jpeg, tmp_path):
    r = post(client, tagged_jpeg)
    assert r.status_code == 200, r.data[:200]
    assert r.mimetype == "image/jpeg"
    assert (r.headers["X-Width"], r.headers["X-Height"]) == ("321", "207")
    assert int(r.headers["X-Tags-Before"]) > int(r.headers["X-Tags-After"])

    out = save(tmp_path, r.data)
    with Image.open(out) as im:
        assert im.size == (321, 207)
    tags = exif(out)
    leaked = [k for k in tags if any(p in k.split(":")[-1] for p in PRIVATE) and not k.startswith(("System:", "File:"))]
    assert leaked == [], leaked
    assert not any(k.startswith("GPS") or ":GPS" in k for k in tags)
    assert AI_TYPE in str(tags.get("XMP-iptcExt:DigitalSourceType", ""))


def test_ai_label_none_adds_nothing(client, tagged_jpeg, tmp_path):
    r = post(client, tagged_jpeg, ai_label="none")
    assert r.status_code == 200
    tags = exif(save(tmp_path, r.data))
    assert "XMP-iptcExt:DigitalSourceType" not in tags
    assert AI_TYPE not in json.dumps(tags)
    assert not any(":GPS" in k or k.endswith(":Make") or k.endswith(":Model") for k in tags)


def test_png_roundtrip(client, tmp_path):
    buf = io.BytesIO()
    Image.new("RGB", (64, 96), (10, 200, 10)).save(buf, "PNG")
    r = post(client, buf.getvalue(), name="x.png")
    assert r.status_code == 200 and r.mimetype == "image/png"
    with Image.open(io.BytesIO(r.data)) as im:
        assert im.size == (64, 96)


def test_wrong_token_is_401(client, tagged_jpeg):
    assert post(client, tagged_jpeg, headers={"X-Cleaner-Token": "nope"}).status_code == 401
    assert post(client, tagged_jpeg, headers={}).status_code == 401


def test_unset_token_refuses_everything(client, tagged_jpeg, monkeypatch):
    monkeypatch.delenv("CLEANER_TOKEN")
    assert post(client, tagged_jpeg, headers={"X-Cleaner-Token": ""}).status_code == 401


def test_gif_is_415(client):
    buf = io.BytesIO()
    Image.new("RGB", (10, 10)).save(buf, "GIF")
    assert post(client, buf.getvalue(), name="a.gif").status_code == 415


def test_too_large_is_413(client, monkeypatch, tagged_jpeg):
    monkeypatch.setattr(cleaner_app, "API_MAX_BYTES", 1000)
    assert post(client, tagged_jpeg).status_code == 413


def test_does_not_touch_ui_state(client, tagged_jpeg):
    before = (len(cleaner_app.processed_history), sorted(os.listdir(cleaner_app.OUTPUT_DIR)))
    assert post(client, tagged_jpeg).status_code == 200
    assert (len(cleaner_app.processed_history), sorted(os.listdir(cleaner_app.OUTPUT_DIR))) == before
