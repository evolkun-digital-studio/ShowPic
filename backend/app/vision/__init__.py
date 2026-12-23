"""Shared vision model layer (Phase 2). Use `from app.vision import registry` and `registry.try_get("dinov2-small")`."""

from app.vision.base import Registry
from app.vision.catalog import SPECS

registry = Registry()
for _spec in SPECS:
    registry.register(_spec)
