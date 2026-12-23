import pytest

from app.ai.tools import registry
from tests.tool_case import check_tool


@pytest.mark.asyncio(loop_scope="session")
async def test_model_changer(client):
    img, out = await check_tool(client, "model_changer", {"look": {}})


def test_model_changer_has_no_reference_upload():
    fields = registry["model_changer"].Params.model_fields
    assert "model_reference_key" not in fields and "model_ref_mode" not in fields
