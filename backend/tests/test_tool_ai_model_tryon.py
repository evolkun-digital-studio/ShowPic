import pytest

from tests.tool_case import check_tool


@pytest.mark.asyncio(loop_scope="session")
async def test_ai_model_tryon(client):
    img, out = await check_tool(client, "ai_model_tryon", {})
