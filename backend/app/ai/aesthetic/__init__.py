"""Aesthetic finishing presets (post-generation, deterministic). Separate from garment-fidelity QA by design."""

from app.ai.aesthetic import exclusive

PRESETS = {exclusive.PRESET_VERSION: exclusive}
