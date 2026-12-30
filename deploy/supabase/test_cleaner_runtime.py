"""Opt-in real cleaner + API + storage exercise. Run explicitly, alongside backend conftest."""
import io
import uuid
import zipfile

import pytest
from PIL import Image
from sqlalchemy import text

from app.ai import imaging
from app.core import cleaner, storage
from app.core.config import settings
from app.db.session import sync_session
from app.modules.shoots import cleaning
from tests.conftest import signup
from tests.test_cleaning import make_shoot, keep, db_output

pytestmark = pytest.mark.asyncio(loop_scope="session")


async def test_real_cleaner_new_and_retained_exports(client, monkeypatch):
    assert settings.use_mock_ai
    monkeypatch.setattr(settings, "metadata_cleaner_url", "http://final-cleaner:5000")
    monkeypatch.setattr(settings, "cleaner_token", "final-regression-token-0123456789")
    monkeypatch.setattr(cleaning, "clean_image", cleaner.clean_image)
    # This exercise tests export plumbing; model inference has a separate real ONNX probe.
    monkeypatch.setattr(imaging, "output_Apparel_mask", lambda im, cat: (imaging.Apparel_mask(im), "fallback"))
    h, shoot, usable = await make_shoot(client, n=2)
    stranger = await signup(client, f"real-clean-isolation-{uuid.uuid4().hex[:8]}@example.com")
    for output in usable:
        await keep(client, h, shoot, output)
        row = db_output(output["id"])
        assert row.clean_status == "clean" and row.cleaned_at and not row.clean_error
        assert Image.open(io.BytesIO(storage.get_bytes(row.clean_key))).size == Image.open(io.BytesIO(storage.get_bytes(row.image_key))).size
    for retained in (False, True):
        if retained:
            # An already-kept historical output with a failed cleaner is repaired on download.
            with sync_session() as db:
                db.execute(text("UPDATE outputs SET clean_status='failed',clean_key=NULL,clean_error='historical failure' WHERE shoot_id=:sid"), {"sid": shoot["id"]})
        for output in usable:
            path = f"/v1/shoots/{shoot['id']}/outputs/{output['id']}/download"
            for fmt in ("png", "jpeg"):
                response = await client.get(path, params={"format": fmt}, headers=h)
                assert response.status_code == 200, response.text
                image = Image.open(io.BytesIO(response.content))
                assert image.format == ("JPEG" if fmt == "jpeg" else "PNG")
                assert not image.getexif().get(34853)  # GPS
                assert b"GPSLatitude" not in response.content
            assert (await client.get(path, headers=stranger)).status_code == 404
        response = await client.post(f"/v1/shoots/{shoot['id']}/download-zip", headers=h)
        assert response.status_code == 200, response.text
        with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
            assert len(archive.namelist()) == len(usable)
            for name in archive.namelist():
                Image.open(io.BytesIO(archive.read(name))).verify()
        assert (await client.post(f"/v1/shoots/{shoot['id']}/download-zip", headers=stranger)).status_code == 404
    assert all(db_output(o["id"]).clean_status == "clean" for o in usable)
