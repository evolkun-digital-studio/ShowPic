import uuid

import numpy as np
import pytest
from PIL import Image

from app.ai.tools.processing import Colour
from tests.conftest import signup


@pytest.mark.asyncio(loop_scope="session")
async def test_colour_changer_is_retired(client):
    headers = await signup(client, f"retired-tool-{uuid.uuid4().hex[:8]}@example.com")
    listed = await client.get("/v1/tools", headers=headers)
    assert listed.status_code == 200
    names = {tool["name"] for tool in listed.json()}
    assert "colour_changer" not in names
    assert {"enhance_image", "remove_background", "flatlay"} <= names

    result = await client.post(
        "/v1/tools/colour_changer/jobs",
        headers={**headers, "Idempotency-Key": str(uuid.uuid4())},
        json={"params": {"target_hex": "#CC2020", "item": "product"}},
    )
    assert result.status_code == 410
    assert result.json()["error"]["code"] == "tool_retired"
    history = await client.get("/v1/tools/colour_changer/jobs", headers=headers)
    assert history.status_code == 200
    assert history.json()["items"] == []


def test_colour_changer_qa_for_existing_jobs():
    img = Image.new("RGB", (8, 8), "#CC2020")
    tool = Colour()
    tool.mask = np.ones((img.height, img.width), dtype=bool)
    assert tool.qa(None, img, tool.Params(target_hex="#0000FF", item="top"))["score"] == 0
