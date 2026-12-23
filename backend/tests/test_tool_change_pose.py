import uuid

import pytest

from app.ai import prompts, style_library
from app.db.models import Output
from app.db.session import sync_session
from tests.tool_case import check_tool


@pytest.mark.asyncio(loop_scope="session")
async def test_change_pose(client):
    img, out = await check_tool(client, "change_pose", {"pose": "walking"})
    with sync_session() as db:
        row = db.get(Output, uuid.UUID(out["id"]))
        assert row.generation_meta["style_reference"] is None and "STYLE REFERENCE" not in row.prompt


@pytest.mark.asyncio(loop_scope="session")
async def test_change_pose_from_style_library(client):
    """No pose chosen: the pose comes from a style library photo."""
    img, out = await check_tool(client, "change_pose", {})
    with sync_session() as db:
        row = db.get(Output, uuid.UUID(out["id"]))
        assert style_library.get_entry(row.generation_meta["style_reference"])
        assert "Image 2 is the STYLE REFERENCE" in row.prompt and prompts.STYLE_REFERENCE_RULE in row.prompt
