"""Explicit mocked vision observations. These are contract fixtures, not accuracy evidence."""
from contextlib import contextmanager
from unittest.mock import patch

from app.ai.garment_analysis import Details, Observation, Verification


def observation(**changes):
    return Observation.model_validate({
        "object_detected": "Shirt", "category": "upper_body", "subcategory": "shirt",
        "evidence": "clear", "garment_count": 1, "sufficiently_visible": True,
        "usable": True, "same_product_across_views": True,
        "background_interference": False, "cropped": False, "occluded": False,
        "compression_artifacts": False, "logo_visible": None, **changes,
    })


def details():
    return Details.model_validate({name: [] if name in ("secondary_colours", "distinctive_design_elements",
                                  "aesthetic", "seasonal_suitability", "occasion_suitability", "layering_compatibility") else None
                                   for name in Details.model_fields})


def mock_infer(images, details=False):
    assert images and all(isinstance(raw, bytes) and raw for raw in images)
    if details:
        return Verification(observation=observation(), details=globals()["details"]())
    return observation()


@contextmanager
def classified_as(category):
    """Explicit test-provider selection, independent of filenames and submitted API categories."""
    from app.ai.garment_analysis import GENERATION_CATEGORY, TAXONOMY
    subtype = next(k for k, v in GENERATION_CATEGORY.items() if v == category)
    hierarchy = next(k for k, v in TAXONOMY.items() if subtype in v)

    def infer(images, details=False):
        assert images and all(images)
        obj = observation(category=hierarchy, subcategory=subtype)
        return Verification(observation=obj, details=globals()["details"]()) if details else obj

    with patch("app.ai.garment_analysis.infer", infer):
        yield
