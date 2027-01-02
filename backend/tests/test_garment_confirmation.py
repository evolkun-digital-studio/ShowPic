import uuid

import pytest
from pydantic import ValidationError

from app.modules.garments.router import ApparelConfirmIn
from tests.conftest import signup
from tests.test_flow import ready_Apparel

SCREENSHOT_COLOURS = ['multicolor', 'cream', 'green', 'pink', 'blue', 'orange', 'purple', 'black']


def test_confirmation_accepts_full_scanner_palette_and_keeps_a_bound():
    assert ApparelConfirmIn(colour_names=SCREENSHOT_COLOURS).colour_names == SCREENSHOT_COLOURS
    assert len(ApparelConfirmIn(colour_names=[f'colour {i}' for i in range(16)]).colour_names) == 16
    with pytest.raises(ValidationError):
        ApparelConfirmIn(colour_names=[f'colour {i}' for i in range(17)])


@pytest.mark.asyncio(loop_scope='session')
async def test_multicolour_details_confirmation_saves_without_rescanning(client):
    owner = await signup(client, f'confirm-colours-{uuid.uuid4().hex}@example.com')
    garment = await ready_Apparel(client, owner)
    proof = garment['Apparel_json']['verification']
    response = await client.post(f"/v1/Apparels/{garment['id']}/confirm", headers=owner, json={
        'colour_names': SCREENSHOT_COLOURS, 'pattern': 'stripes',
        'must_keep': ['multicolor abstract pattern', 'ribbed cuffs and hem'],
        'notes': 'Sleeves: long; Collar: crew neck; Neckline: round; Texture: knit; Cuffs: ribbed'})
    assert response.status_code == 200, response.text
    saved = response.json()
    assert saved['confirmed'] is True
    assert saved['Apparel_json']['confirmed']['colour_names'] == SCREENSHOT_COLOURS
    assert saved['Apparel_json']['verification'] == proof
