import pytest

from tests.tool_case import check_tool


@pytest.mark.asyncio(loop_scope="session")
async def test_change_scene(client):
    img, out = await check_tool(client, "change_scene", {"scene": "beach"})
