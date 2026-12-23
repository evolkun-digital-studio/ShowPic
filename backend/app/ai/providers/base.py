from dataclasses import dataclass, field


class ProviderError(Exception):
    """Temporary provider failure (rate limit, timeout, 5xx). Safe to retry with backoff."""


class PermanentProviderError(Exception):
    """Do not retry: bad request, content blocked, spend cap reached."""


@dataclass
class GenerationRequest:
    prompt: str
    Apparel_png: bytes
    reference_pngs: list[bytes] = field(default_factory=list)
    model: str = ""
    size: str = "1024x1536"
    quality: str = "high"  # always explicit, never "auto"
    seed: int = 0
    preset_kind: str = "studio"


@dataclass
class GenerationResult:
    image_png: bytes
    provider: str
    model: str
    tokens_in: int = 0
    tokens_out: int = 0
    cost_usd: float = 0.0
    latency_ms: int = 0
    request_id: str | None = None
    meta: dict = field(default_factory=dict)


class ImageProvider:
    name = "base"
    supports_seed = False

    def generate(self, req: GenerationRequest) -> GenerationResult:  # pragma: no cover
        raise NotImplementedError
