import pytest

from tests.tool_case import check_tool


@pytest.mark.asyncio(loop_scope="session")
async def test_model_changer(client):
    img, out = await check_tool(client, "model_changer", {"look": {}})
