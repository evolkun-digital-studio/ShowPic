from collections.abc import Callable
from dataclasses import dataclass, field


class ProviderError(Exception):
    """Temporary provider failure (rate limit, timeout, 5xx). Safe to retry with backoff."""


class PermanentProviderError(Exception):
    """Do not retry: bad request, content blocked, spend cap reached."""


@dataclass
class GenerationRequest:
    prompt: str
    Apparel_png: bytes
    reference_pngs: list[bytes] = field(default_factory=list)  # PNG unless reference_mimes says otherwise
    reference_mimes: list[str] = field(default_factory=list)  # per reference; missing = image/png
    model: str = ""
    size: str = "1024x1536"
    quality: str = "high"  # always explicit, never "auto"
    # Per-try random number. Only the mock provider uses it (deterministic test images); OpenAI's images.edit takes no
    # seed, so real outputs are not reproducible from it. Stored as outputs.attempt_nonce.
    nonce: int = 0
    preset_kind: str = "studio"
    partial_images: int = 0  # generate_stream only: partial frames to stream (0-3)
    # Reference-locked edits (app.locked): the library photograph to edit, sent as the FIRST image, then the
    # product, then reference_pngs. mask_png (optional, same size as base_png, transparent = may change) limits
    # the edit. Both None = the legacy request, byte-for-byte unchanged.
    base_png: bytes | None = None
    mask_png: bytes | None = None


@dataclass
class GenerationResult:
    image_png: bytes
    provider: str
    model: str
    tokens_in: int = 0
    tokens_out: int = 0
    cost_usd: float = 0.0
    latency_ms: int = 0
    meta: dict = field(default_factory=dict)
    first_partial_ms: int | None = None  # generate_stream: ms from the call to the first partial frame


# on_partial(index, image bytes): called from the provider's thread for each partial frame
OnPartial = Callable[[int, bytes], None]


class ImageProvider:
    name = "base"

    def generate(self, req: GenerationRequest) -> GenerationResult:  # pragma: no cover
        raise NotImplementedError

    def generate_stream(self, req: GenerationRequest, on_partial: OnPartial) -> GenerationResult:
        """Like generate, calling on_partial for each partial frame as it arrives. Providers that cannot stream
        just generate (no partials); the result is the same either way."""
        return self.generate(req)
