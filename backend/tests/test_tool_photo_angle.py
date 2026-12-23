import pytest

from tests.tool_case import check_tool


@pytest.mark.asyncio(loop_scope="session")
async def test_photo_angle(client):
    img, out = await check_tool(client, "photo_angle", {"angle": "front"})
