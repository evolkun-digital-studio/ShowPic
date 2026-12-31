import io
import uuid

from PIL import Image

from app.ai import prompts
from app.ai.tools import registry
from app.core import storage
from app.core.config import settings
from app.db.models import Output
from app.db.session import sync_session
from tests.conftest import Apparel_photo, get_url, signup, upload


async def check_tool(client, name, params):
    h = await signup(client, f"{uuid.uuid4().hex}@example.com")
    tool = registry[name]
    key = await upload(client, h, Apparel_photo(size=(600, 800)))
    if tool.needs_garment:
        from tests.vision_fixtures import classified_as
        with classified_as("dress"):
            garment = await client.post(
                "/v1/Apparels", headers=h, json={"name": "Dress", "category": "dress", "source_keys": [key]}
            )
        body = {"garment_id": garment.json()["id"]}
    else:
        body = {"source_keys": [key]}
    if name == "ai_model_tryon":
        presets = (await client.get("/v1/presets", headers=h)).json()
        params["preset_id"] = next(p["id"] for p in presets if p["slug"] == "studio-white")
    url = f"/v1/tools/{name}/jobs"
    headers = {**h, "Idempotency-Key": str(uuid.uuid4())}
    bad = await client.post(url, headers=headers, json={**body, "params": {**params, "unknown": 1}})
    assert bad.status_code == 422
    if not tool.needs_garment and name != "remove_background":
        err = await client.post(url, headers=headers, json={**body, "params": params})
        assert err.status_code == 422 and err.json()["error"]["code"] == "consent_required"
        params["consent_confirmed"] = True
    body["params"] = params
    result = await client.post(url, headers=headers, json=body)
    assert result.status_code == 201, result.text
    sid = result.json()["id"]
    assert (await client.post(url, headers=headers, json=body)).json()["id"] == sid
    jobs = (await client.get(url, headers=h)).json()["items"]
    job = jobs[0]
    assert job["id"] == sid and job["status"] == "done", job
    out = job["outputs"][0]
    with sync_session() as db:
        row = db.get(Output, uuid.UUID(out["id"]))
        if not tool.local:
            for rule in [prompts.FIDELITY_RULES, prompts.ANATOMY_RULES, "PRESERVE: " + tool.preserve]:
                assert rule in row.prompt
        else:
            assert row.provider == "local" and not row.cost_usd
    # The browser only gets the watermarked preview of an unkept result
    assert out["preview"] and row.preview_key and row.image_key not in result.text + str(jobs)
    preview = Image.open(io.BytesIO((await get_url(client, out["image_url"])).content))
    assert preview.format == "JPEG" and max(preview.size) <= settings.preview_max_side
    # Tool-specific checks look at the stored full-resolution result
    img = Image.open(io.BytesIO(storage.get_bytes(row.image_key)))
    assert img.format == "PNG"
    assert (await client.get("/v1/credits", headers=h)).json()["balance"] == 20 - tool.credits_per_image
    assert (await client.post(f"/v1/shoots/{sid}/finalize", headers=h)).json()["finalized"]
    assert (await client.get("/v1/credits", headers=h)).json()["balance"] == 20
    return img, out
