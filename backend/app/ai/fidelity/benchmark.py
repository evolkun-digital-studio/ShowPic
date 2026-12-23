"""Consent, labels, image integrity, and identity-safe splits for benchmark V1."""

import hashlib
from collections import defaultdict
from pathlib import Path

from PIL import Image
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

SPLITS = ("development", "validation", "test")
LABEL_VALUES = ("pass", "fail", "not_visible", "uncertain", "not_applicable")
FAILURE_TYPES = (
    "COLOUR_CHANGED", "LOGO_MISSING", "LOGO_CHANGED", "LOGO_MOVED", "LOGO_ADDED",
    "PRINT_MISSING", "PRINT_CHANGED", "TEXT_CORRUPTED", "POCKET_MISSING", "POCKET_ADDED",
    "COLLAR_CHANGED", "SLEEVE_CHANGED", "CLOSURE_CHANGED", "TEXTURE_CHANGED",
    "SILHOUETTE_CHANGED", "GARMENT_CATEGORY_CHANGED", "GARMENT_OCCLUDED",
    "GARMENT_PARTIALLY_MISSING", "MULTIPLE_MAJOR_CHANGES",
)
ATTRIBUTES = ("colour", "category", "logo", "print", "text", "components", "texture", "silhouette")


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Consent(StrictModel):
    status: str
    scope: str
    record_id: str = Field(min_length=1)

    @model_validator(mode="after")
    def approved_for_benchmark(self):
        if self.status != "approved" or self.scope != "garment_fidelity_benchmark":
            raise ValueError("Explicit benchmark consent is required")
        return self


class ImageRef(StrictModel):
    path: str = Field(min_length=1)
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


class Labels(StrictModel):
    colour: str
    category: str
    logo: str
    print: str
    text: str
    components: str
    texture: str
    silhouette: str

    @field_validator(*ATTRIBUTES)
    @classmethod
    def valid_label(cls, value: str) -> str:
        if value not in LABEL_VALUES:
            raise ValueError(f"Expected one of {LABEL_VALUES}")
        return value


class Adjudication(StrictModel):
    status: str
    reviewer_ids: list[str] = Field(min_length=1)

    @model_validator(mode="after")
    def final(self):
        if self.status != "final" or len(set(self.reviewer_ids)) != len(self.reviewer_ids):
            raise ValueError("A final, independently identified reviewer decision is required")
        return self


class Pair(StrictModel):
    benchmark_version: str
    pair_id: str = Field(min_length=1)
    garment_id: str = Field(min_length=1)
    split: str | None = None
    source: ImageRef
    generated: ImageRef
    category: str = Field(min_length=1)
    preset_kind: str = "studio"
    sampling_group: str
    consent: Consent
    adjudication: Adjudication
    acceptable: bool = Field(strict=True)
    severity: str
    labels: Labels
    failure_types: list[str]

    @model_validator(mode="after")
    def consistent(self):
        if self.benchmark_version != "garment-fidelity-benchmark-v1":
            raise ValueError("Unsupported benchmark version")
        if self.split is not None and self.split not in SPLITS:
            raise ValueError("Unknown split")
        if self.preset_kind not in ("studio", "flatlay", "lifestyle"):
            raise ValueError("Unknown preset kind")
        if self.sampling_group not in ("representative", "challenge"):
            raise ValueError("Unknown sampling group")
        if self.severity not in ("none", "minor", "major", "critical"):
            raise ValueError("Unknown severity")
        if any(value not in FAILURE_TYPES for value in self.failure_types):
            raise ValueError("Unknown failure type")
        if len(set(self.failure_types)) != len(self.failure_types):
            raise ValueError("Duplicate failure type")
        if self.acceptable and (self.severity in ("major", "critical") or self.failure_types):
            raise ValueError("Acceptable pair cannot carry major/critical failures")
        if not self.acceptable and self.severity == "none":
            raise ValueError("Unacceptable pair needs a severity")
        return self


def load_pairs(manifest: Path, *, require_splits: bool = False, verify_images: bool = True) -> list[Pair]:
    pairs = []
    seen_ids = set()
    splits_by_garment = defaultdict(set)
    garment_by_source = defaultdict(set)
    splits_by_source = defaultdict(set)
    seen_outputs = set()
    for number, line in enumerate(manifest.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            pair = Pair.model_validate_json(line)
            if pair.pair_id in seen_ids:
                raise ValueError("Duplicate pair_id")
            if pair.generated.sha256 in seen_outputs:
                raise ValueError("Duplicate generated image")
            if require_splits and pair.split is None:
                raise ValueError("Missing split")
            if verify_images:
                for ref in (pair.source, pair.generated):
                    path = (manifest.parent / ref.path).resolve()
                    if not path.is_relative_to(manifest.parent.resolve()) or not path.is_file():
                        raise ValueError(f"Missing or out-of-directory image: {ref.path}")
                    data = path.read_bytes()
                    if hashlib.sha256(data).hexdigest() != ref.sha256:
                        raise ValueError(f"Image hash mismatch: {ref.path}")
                    with Image.open(path) as image:
                        image.verify()
            seen_ids.add(pair.pair_id)
            seen_outputs.add(pair.generated.sha256)
            splits_by_garment[pair.garment_id].add(pair.split)
            garment_by_source[pair.source.sha256].add(pair.garment_id)
            splits_by_source[pair.source.sha256].add(pair.split)
            pairs.append(pair)
        except ValueError as exc:
            raise ValueError(f"Manifest line {number}: {exc}") from exc
    if not pairs:
        raise ValueError("Manifest is empty")
    if any(len(value) > 1 for value in splits_by_garment.values()):
        raise ValueError("Garment identity spans splits")
    if any(len(value) > 1 for value in garment_by_source.values()):
        raise ValueError("One source image is assigned to multiple garment identities")
    if any(len(value) > 1 for value in splits_by_source.values()):
        raise ValueError("One source image spans splits")
    return pairs


def assigned_split(garment_id: str, salt: str) -> str:
    """Stable under row ordering and additions; a salt creates a versioned split assignment."""
    digest = hashlib.sha256(f"{salt}\0{garment_id}".encode()).digest()
    bucket = int.from_bytes(digest[:8], "big") / 2**64
    return "development" if bucket < 0.6 else "validation" if bucket < 0.8 else "test"


def write_splits(pairs: list[Pair], output: Path, salt: str) -> None:
    if output.exists():
        raise FileExistsError(f"Refusing to overwrite {output}")
    if any(pair.split is not None for pair in pairs):
        raise ValueError("Split assignment only accepts unsplit manifests")
    with output.open("x", encoding="utf-8", newline="\n") as stream:
        for pair in pairs:
            assigned = pair.model_copy(update={"split": assigned_split(pair.garment_id, salt)})
            stream.write(assigned.model_dump_json() + "\n")
