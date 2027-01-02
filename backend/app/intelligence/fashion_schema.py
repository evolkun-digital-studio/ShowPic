"""Untrusted documents never become prompt instructions. Only typed fashion facts cross this boundary."""
from typing import Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator, model_validator

from app.ai.garment_analysis import TAXONOMY

COLORS = ('black', 'white', 'cream', 'grey', 'navy', 'blue', 'brown', 'beige', 'olive', 'green', 'red',
          'pink', 'purple', 'yellow', 'orange', 'silver', 'gold')
AESTHETICS = ('streetwear', 'vintage', 'workwear', 'old_money', 'minimalist', 'y2k', 'athleisure',
              'smart_casual', 'business_casual', 'techwear', 'formal', 'contemporary', 'oversized', 'luxury_casual')


class Component(BaseModel):
    model_config = ConfigDict(extra='forbid')
    slot: Literal['upper', 'bottom', 'innerwear', 'outerwear', 'footwear', 'accessory', 'full_body']
    category: str = Field(max_length=40)
    color: Literal[COLORS] | None = None
    fit: Literal['slim', 'regular', 'relaxed', 'oversized'] | None = None

    @field_validator('category')
    @classmethod
    def category_known(cls, value):
        if value not in {c for group in TAXONOMY.values() for c in group}:
            raise ValueError('Unknown fashion category')
        return value

    @model_validator(mode='after')
    def matching_region(self):
        group = ('lower_body' if self.slot == 'bottom' else 'full_body' if self.slot == 'full_body' else
                 'footwear' if self.slot == 'footwear' else 'accessories' if self.slot == 'accessory' else 'upper_body')
        if self.category not in TAXONOMY[group]:
            raise ValueError('Component category does not match its body region')
        return self


class FashionAttributes(BaseModel):
    model_config = ConfigDict(extra='forbid')
    components: list[Component] = Field(min_length=1, max_length=8)
    aesthetic: list[Literal[AESTHETICS]] = Field(default_factory=list, max_length=5)
    season: list[Literal['spring', 'summer', 'autumn', 'winter', 'all']] = Field(default_factory=list, max_length=4)
    occasion: Literal['casual', 'business', 'formal', 'sport', 'evening'] | None = None
    region: str | None = Field(default=None, pattern=r'^[A-Z]{2}$')
    canonical_product_id: str | None = Field(default=None, max_length=160, pattern=r'^[A-Za-z0-9:.+_-]+$')


class ObservationImport(BaseModel):
    model_config = ConfigDict(extra='forbid')
    external_id: str = Field(min_length=1, max_length=160)
    content_hash: str = Field(pattern=r'^[0-9a-f]{64}$')
    source_url: str = Field(min_length=1, max_length=500, pattern=r'^https://[^\s]+$')
    attributes: FashionAttributes
    historical: bool = False
    fixture: bool = False
    published_at: AwareDatetime | None = None
