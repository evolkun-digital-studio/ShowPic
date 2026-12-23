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
    "DETAIL_MISSING", "DETAIL_ADDED",  # Phase 2B rater reasons "missing detail" / "hallucinated detail"
)
# Short failure reasons a rater may tick (Phase 2B annotation tool) and the failure type each maps to.
FAILURE_REASONS = {
    "wrong_colour": "COLOUR_CHANGED", "missing_logo": "LOGO_MISSING", "altered_print": "PRINT_CHANGED",
    "wrong_material": "TEXTURE_CHANGED", "missing_detail": "DETAIL_MISSING", "wrong_silhouette": "SILHOUETTE_CHANGED",
    "hallucinated_detail": "DETAIL_ADDED", "other": None,
}
ATTRIBUTES = ("colour", "category", "logo", "print", "text", "components", "texture", "silhouette")
# garment-fidelity-benchmark-v1: pass/fail labels (current-QA baseline). showpic-fidelity-benchmark-v1 adds graded,
# per-rater ratings (Phase 2 brief section 9) and is the version every new-signal experiment must use.
BENCHMARK_VERSIONS = ("garment-fidelity-benchmark-v1", "showpic-fidelity-benchmark-v1")
RATING_DIMENSIONS = ("colour", "logo", "print", "material", "construction", "silhouette", "overall_identity",
                     "realism")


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


class Rating(StrictModel):
    """One blinded rater's judgement. Scores are 1 (unrecognisable) .. 5 (faithful); None = not applicable/visible."""

    rater_id: str = Field(min_length=1)
    blinded: bool = Field(strict=True)
    colour: int | None = Field(None, ge=1, le=5)
    logo: int | None = Field(None, ge=1, le=5)
    print: int | None = Field(None, ge=1, le=5)
    material: int | None = Field(None, ge=1, le=5)
    construction: int | None = Field(None, ge=1, le=5)
    silhouette: int | None = Field(None, ge=1, le=5)
    overall_identity: int = Field(ge=1, le=5)
    realism: int = Field(ge=1, le=5)
    keep_intent: bool = Field(strict=True)
    redo_intent: bool = Field(strict=True)
    failure_reasons: list[str] = Field(default_factory=list)

    @field_validator("failure_reasons")
    @classmethod
    def known_reasons(cls, value: list[str]) -> list[str]:
        unknown = set(value) - set(FAILURE_REASONS)
        if unknown or len(set(value)) != len(value):
            raise ValueError(f"failure_reasons must be distinct values of {sorted(FAILURE_REASONS)}")
        return value

    @model_validator(mode="after")
    def intents(self):
        if self.keep_intent and self.redo_intent:
            raise ValueError("A rater cannot both keep and redo the same image")
        if not self.blinded:
            raise ValueError("Ratings must be blinded (rater did not see which system or score produced the image)")
        return self


class Lineage(StrictModel):
    """Where a benchmark pair came from. Opaque refs only (HMAC of internal ids): no names, emails or raw UUIDs."""

    workspace_ref: str = Field(min_length=8)
    garment_ref: str = Field(min_length=8)
    shoot_ref: str = Field(min_length=8)
    output_ref: str = Field(min_length=8)
    attempt_ref: str = Field(min_length=8)
    attempt_number: int = Field(ge=1)
    source_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    source_versions: dict = Field(default_factory=dict)  # generation_attempts.input_artifact_versions
    provider: str
    provider_model: str
    prompt_version: str | None = None
    qa_version: str | None = None
    production_qa_score: float | None = None  # never shown to raters
    selected: bool = Field(strict=True)
    outcome: str  # kept | delivered | redone | discarded_qa | needs_review
    redo_reason: str | None = None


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
    # showpic-fidelity-benchmark-v1 only
    ratings: list[Rating] | None = None
    material: str | None = None  # denim, canvas, leather, knit, fleece, corduroy, wool, ... (slice key)
    attributes: list[str] = Field(default_factory=list)  # light, dark, patterned, logo, printed, difficult_material
    lineage: Lineage | None = None

    @model_validator(mode="after")
    def consistent(self):
        if self.benchmark_version not in BENCHMARK_VERSIONS:
            raise ValueError("Unsupported benchmark version")
        if self.benchmark_version == "showpic-fidelity-benchmark-v1":
            if not self.ratings:
                raise ValueError("showpic-fidelity-benchmark-v1 pairs need at least one rating")
            if self.lineage is None:
                raise ValueError("showpic-fidelity-benchmark-v1 pairs need lineage")
            if self.lineage.source_sha256 != self.source.sha256:
                raise ValueError("lineage source_sha256 does not match the source image")
            raters = [r.rater_id for r in self.ratings]
            if len(set(raters)) != len(raters):
                raise ValueError("Duplicate rater on one pair")
        elif self.ratings is not None:
            raise ValueError("ratings require showpic-fidelity-benchmark-v1")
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
    seen_attempts = set()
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
            if pair.lineage is not None:
                if pair.lineage.attempt_ref in seen_attempts:
                    raise ValueError("Generation attempt used twice")
                seen_attempts.add(pair.lineage.attempt_ref)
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
    if len({pair.benchmark_version for pair in pairs}) > 1:
        raise ValueError("Manifest mixes benchmark versions")
    if any(len(value) > 1 for value in splits_by_garment.values()):
        raise ValueError("Garment identity spans splits")
    if any(len(value) > 1 for value in garment_by_source.values()):
        raise ValueError("One source image is assigned to multiple garment identities")
    if any(len(value) > 1 for value in splits_by_source.values()):
        raise ValueError("One source image spans splits")
    return pairs


def mean_rating(pair: Pair, dimension: str) -> float | None:
    values = [getattr(r, dimension) for r in pair.ratings or [] if getattr(r, dimension) is not None]
    return sum(values) / len(values) if values else None


def intent_rate(pair: Pair, intent: str) -> float | None:
    return sum(getattr(r, intent) for r in pair.ratings) / len(pair.ratings) if pair.ratings else None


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
