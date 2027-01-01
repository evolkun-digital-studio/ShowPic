"""Deterministic policy and adapter contracts. No real inference or accuracy measurements."""
import base64
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from app.ai import garment_analysis as vision, imaging
from app.scripts.benchmark_garments import metrics
from tests.conftest import Apparel_photo
from tests.vision_fixtures import observation

REAL_INFER = vision.infer


@pytest.mark.parametrize("category,subtype", [
    (category, subtype) for category, subtypes in vision.TAXONOMY.items() for subtype in subtypes
])
def test_recognition_only_enables_explicit_generation_capabilities(category, subtype):
    obj = observation(category=category, subcategory=subtype)
    result = vision.decide(obj, obj)
    assert result.can_proceed is (subtype in vision.GENERATION_CATEGORY)
    assert result.confidence is None


@pytest.mark.parametrize("name", ["Frying pan", "Novel household object", "Laptop", "Scenery", "Text-only image"])
def test_non_garment_rejection_is_open_ended(name):
    obj = observation(object_detected=name, category="non_garment", subcategory=None, garment_count=0)
    result = vision.decide(obj)
    assert result.rejection_reason == "NON_GARMENT_OBJECT"
    assert result.can_proceed is False


def test_secondary_reading_and_multiview_agreement_are_required():
    obj = observation()
    assert vision.decide(obj).can_proceed is False
    assert vision.decide(obj, observation(evidence="uncertain")).can_proceed is False
    assert vision.decide(obj, observation(garment_count=2)).rejection_reason == "MULTIPLE_PRODUCTS"
    assert vision.decide(obj, observation(same_product_across_views=False), view_count=2).can_proceed is False
    assert vision.decide(obj, observation(same_product_across_views=None), view_count=2).can_proceed is False
    assert vision.decide(obj, obj, view_count=2).can_proceed is True


def test_schema_rejects_cross_category_labels_and_invented_probability():
    raw = observation().model_dump()
    with pytest.raises(ValidationError):
        vision.Observation.model_validate({**raw, "subcategory": "frying_pan"})
    with pytest.raises(ValidationError):
        vision.Observation.model_validate({**raw, "confidence": 0.99})


def test_adapter_sends_decoded_pixels_without_category_or_filename_hints(monkeypatch):
    captured = {}
    def parse(**kwargs):
        captured.update(kwargs)
        return SimpleNamespace(status="completed", output_parsed=observation())
    monkeypatch.setattr(vision.settings, "openai_api_key", "fake-contract-test-key")
    monkeypatch.setattr(vision.settings, "garment_vision_model", "fake-contract-model")
    monkeypatch.setattr(vision, "_client", lambda *_: SimpleNamespace(responses=SimpleNamespace(parse=parse)))
    original = Apparel_photo(size=(320, 480))
    assert REAL_INFER([original]).subcategory == "shirt"
    content = captured["input"][0]["content"]
    sent = base64.b64decode(content[1]["image_url"].split(",", 1)[1])
    assert imaging.load(sent).size == (320, 480)
    assert captured["store"] is False
    assert captured["text_format"] is vision.Observation
    assert "filename" not in content[0]["text"].lower()


def test_benchmark_empty_population_reports_unknown_metrics():
    result = metrics([])
    assert result["count"] == 0
    assert result["non_garment_false_acceptance_rate"] is None
    assert result["average_ms"] is None and result["p95_ms"] is None
