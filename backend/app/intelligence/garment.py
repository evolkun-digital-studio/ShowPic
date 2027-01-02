"""Versioned views of measured scanner facts; missing attributes remain unknown."""
from pydantic import BaseModel, ConfigDict, Field

PROFILE_VERSION = "garment-profile-v1"


class GarmentIntelligenceProfile(BaseModel):
    model_config = ConfigDict(extra="forbid")
    schema_version: str = PROFILE_VERSION
    category: str | None = None
    subcategory: str | None = None
    primary_color: str | None = None
    secondary_colors: list[str] = Field(default_factory=list)
    fabric_appearance: str | None = None
    texture: str | None = None
    pattern: str | None = None
    fit: str | None = None
    silhouette: str | None = None
    sleeve_length: str | None = None
    garment_length: str | None = None
    collar_type: str | None = None
    neckline: str | None = None
    buttons: int | None = None
    zippers: str | None = None
    pockets: str | None = None
    cuffs: str | None = None
    logo_present: bool | None = None
    logo_location: str | None = None
    logo_box: list[float] | None = None
    brand_text: str | None = None
    embroidery: str | None = None
    graphic_design: list[str] = Field(default_factory=list)
    orientation: str | None = None
    aesthetic: list[str] = Field(default_factory=list)
    seasonal_suitability: list[str] = Field(default_factory=list)
    occasion_suitability: list[str] = Field(default_factory=list)
    layering_compatibility: list[str] = Field(default_factory=list)
    image_quality: dict = Field(default_factory=dict)
    occlusion: bool | None = None
    confidence: None = None
    evidence: str = "scanner_observations_uncalibrated"


def profile(analysis: dict, quality: dict | None = None) -> dict:
    aliases = {"primary_color": "primary_colour", "secondary_colors": "secondary_colours",
               "fabric_appearance": "material", "texture": "fabric_texture", "buttons": "button_count",
               "zippers": "zipper_position", "pockets": "pocket_placement", "logo_present": "logo_detected",
               "logo_location": "logo_position", "brand_text": "printed_text",
               "graphic_design": "distinctive_design_elements"}
    values = {key: analysis[source] for key, source in aliases.items() if source in analysis}
    for key in GarmentIntelligenceProfile.model_fields:
        if key not in aliases and key not in {"schema_version", "confidence", "evidence", "image_quality"} and key in analysis:
            values[key] = analysis[key]
    quality = quality or {}
    values.update(image_quality=quality, occlusion=quality.get("visual", {}).get("occluded"))
    return GarmentIntelligenceProfile(**values).model_dump()
