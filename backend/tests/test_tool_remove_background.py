import pytest

from tests.tool_case import check_tool


@pytest.mark.asyncio(loop_scope="session")
async def test_remove_background(client):
    img, out = await check_tool(client, "remove_background", {"subject": "product", "background": "transparent"})
    assert img.mode == "RGBA" and img.getpixel((0, 0))[3] == 0 and img.getpixel((300, 300))[3] > 240
