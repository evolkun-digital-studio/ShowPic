import pytest

from tests.tool_case import check_tool


@pytest.mark.asyncio(loop_scope="session")
async def test_colour_changer(client):
    img, out = await check_tool(client, "colour_changer", {"target_hex": "#CC2020", "item": "product"})
    import numpy as np

    from app.ai.tools.processing import Colour

    tool = Colour()
    tool.mask = np.ones((img.height, img.width), dtype=bool)
    assert tool.qa(None, img, tool.Params(target_hex="#0000FF", item="top"))["score"] == 0
