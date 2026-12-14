import pytest

from tests.tool_case import check_tool


@pytest.mark.asyncio(loop_scope="session")
async def test_dress_tryon(client):
    img, out = await check_tool(client, "dress_tryon", {"length": "floor", "occasion": "studio"})
