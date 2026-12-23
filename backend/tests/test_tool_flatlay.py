import pytest

from tests.tool_case import check_tool


@pytest.mark.asyncio(loop_scope="session")
async def test_flatlay(client):
    img, out = await check_tool(
        client, "flatlay", {"surface": "linen", "arrangement": "laid_flat", "props": "none", "shadow": "soft"}
    )
