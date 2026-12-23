import pytest

from tests.tool_case import check_tool


@pytest.mark.asyncio(loop_scope="session")
async def test_enhance_image(client):
    img, out = await check_tool(client, "enhance_image", {"upscale": "2x"})
    assert img.size == (1200, 1600) and out["qa_details"]["ssim"] >= 0.9
