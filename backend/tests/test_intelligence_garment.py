import pytest
from pydantic import ValidationError

from app.ai.garment_analysis import Details
from app.intelligence.garment import profile


def test_profile_preserves_unknown_and_observed_values():
    result = profile({"category": "upper_body", "subcategory": "jacket", "primary_colour": "brown",
                      "logo_detected": True, "printed_text": "visible lettering", "sleeve_length": "full"},
                     {"visual": {"occluded": False}, "warnings": ["low_resolution"]})
    assert result["primary_color"] == "brown"
    assert result["sleeve_length"] == "full"
    assert result["logo_present"] is True
    assert result["fabric_appearance"] is None
    assert result["logo_box"] is None
    assert result["confidence"] is None
    assert result["occlusion"] is False


def test_logo_coordinates_are_not_invented_or_outside_image():
    from tests.vision_fixtures import mock_infer
    values = mock_infer([b"explicit-test-image"], details=True).details.model_dump()
    assert Details(**values).logo_box is None
    with pytest.raises(ValidationError):
        Details(**{**values, "logo_box": [0.5, 0.1, 0.2, 0.9]})


@pytest.mark.parametrize('box', [[488, 158, 525, 195], [0.5, 0.1, 0.2, 0.9],
    [-0.1, 0.1, 0.2, 0.9], [0.1, 0.2, 0.3], 'unknown', [True, 0.1, 0.3, 0.4]])
def test_provider_optional_logo_box_never_fails_an_otherwise_valid_scan(box):
    from app.ai.garment_analysis import Verification, _ProviderVerification
    from tests.vision_fixtures import mock_infer
    data = mock_infer([b'explicit-fixture'], details=True).model_dump()
    data['details']['logo_box'] = box
    response = _ProviderVerification.model_validate(data)
    result = Verification.model_validate(response.model_dump())
    assert result.details.logo_box is None
    assert result.observation.subcategory == 'shirt'


def test_provider_preserves_valid_logo_box_and_still_rejects_invalid_identity():
    from app.ai.garment_analysis import _ProviderVerification
    from tests.vision_fixtures import mock_infer
    data = mock_infer([b'explicit-fixture'], details=True).model_dump()
    data['details']['logo_box'] = [0.1, 0.2, 0.3, 0.4]
    assert _ProviderVerification.model_validate(data).details.logo_box == data['details']['logo_box']
    data['observation']['subcategory'] = 'invented_category'
    with pytest.raises(ValidationError):
        _ProviderVerification.model_validate(data)


def test_real_provider_parser_discards_pixel_logo_box_and_returns_authoritative_schema(monkeypatch):
    from types import SimpleNamespace
    from app.ai import garment_analysis as vision
    from tests.vision_fixtures import mock_infer
    data = mock_infer([b'explicit-fixture'], details=True).model_dump()
    data['details']['logo_box'] = [488, 158, 525, 195]
    def parse(**kwargs):
        return SimpleNamespace(status='completed', output_parsed=kwargs['text_format'].model_validate(data))
    monkeypatch.setattr(vision.settings, 'garment_vision_model', 'explicit-test-provider')
    monkeypatch.setattr(vision.settings, 'openai_api_key', 'fixture-only')
    monkeypatch.setattr(vision.imaging, 'provider_image', lambda *args: (b'fixture', 'image/jpeg'))
    monkeypatch.setattr(vision, '_client', lambda *args: SimpleNamespace(responses=SimpleNamespace(parse=parse)))
    result = vision.infer([b'explicit-fixture'], details=True)
    assert type(result) is vision.Verification
    assert result.details.logo_box is None


@pytest.mark.asyncio(loop_scope="session")
async def test_real_upload_workflow_returns_profile(client):
    import uuid
    from tests.conftest import signup
    from tests.test_flow import ready_Apparel
    owner = await signup(client, f"profile-{uuid.uuid4().hex}@example.com")
    garment = await ready_Apparel(client, owner)
    response = await client.get(f"/v1/Apparels/{garment['id']}", headers=owner)
    assert response.status_code == 200
    result = response.json()["Apparel_json"]["intelligence_profile"]
    assert result["schema_version"] == "garment-profile-v1"
    assert result["subcategory"] == "shirt"
    assert result["confidence"] is None
