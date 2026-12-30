"""Opt-in functional regression isolation; never counts a mock mask as ML success.

The normal suite is unchanged. Generation lifecycle tests use the real baseline fallback instead of
running ONNX on synthetic rectangles. The dedicated real model test and segmentation probes stay real.
"""
import pytest
from PIL import Image


@pytest.fixture(autouse=True)
def synthetic_generation_masks(request, monkeypatch):
    from app.ai import imaging

    if request.node.name == "test_output_Apparel_mask_falls_back_without_clothing":
        return

    class EmptyClothingSession:
        def predict(self, img):
            return [Image.new("L", img.size, 0) for _ in range(3)]

    monkeypatch.setattr(imaging, "_cloth_seg_session", EmptyClothingSession)
