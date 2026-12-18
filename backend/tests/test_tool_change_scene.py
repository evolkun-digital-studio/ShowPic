import uuid

import pytest

from app.ai import style_library
from app.db.models import Output
from app.db.session import sync_session
from tests.tool_case import check_tool


@pytest.mark.asyncio(loop_scope="session")
async def test_change_scene(client):
    img, out = await check_tool(client, "change_scene", {"scene": "beach"})
    with sync_session() as db:
        assert db.get(Output, uuid.UUID(out["id"])).generation_meta["style_reference"] is None


@pytest.mark.asyncio(loop_scope="session")
async def test_change_scene_from_style_library(client):
    """No scene chosen: the setting comes from a style library photo."""
    img, out = await check_tool(client, "change_scene", {})
    with sync_session() as db:
        row = db.get(Output, uuid.UUID(out["id"]))
        entry = style_library.get_entry(row.generation_meta["style_reference"])
        assert entry and entry["setting"] in row.prompt and "Do NOT copy the person" in row.prompt
