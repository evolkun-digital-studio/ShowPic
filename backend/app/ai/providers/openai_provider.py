"""OpenAI GPT Image provider (image edits with Apparel + brand-model references)."""

import base64
import io
import json
import logging
import time
from dataclasses import dataclass

import openai

from app.ai.providers.base import (
    GenerationRequest,
    GenerationResult,
    ImageProvider,
    OnPartial,
    PermanentProviderError,
    ProviderError,
)
from app.core.config import settings

# USD per 1M tokens. Verify against https://developers.openai.com/api/docs/pricing before launch;
# provider_calls stores what each call actually cost so the dashboard shows real numbers.
PRICES = {
    "default": {"text_in": 5.00, "image_in": 8.00, "image_out": 30.00},
}

# Text calls, USD per 1M tokens (in, out). An unlisted model is priced like the most expensive one here, so the daily
# spend cap errs on the safe side. gpt-6-luna read from the pricing page on 2026-12-31.
TEXT_PRICES = {"gpt-6-luna": (0.10, 0.50), "default": (5.00, 30.00)}


def _cost(model: str, usage) -> tuple[int, int, float]:
    if usage is None:
        return 0, 0, 0.0
    p = PRICES.get(model, PRICES["default"])
    details = getattr(usage, "input_tokens_details", None)
    text_in = getattr(details, "text_tokens", 0) or 0
    image_in = getattr(details, "image_tokens", 0) or 0
    tokens_in = getattr(usage, "input_tokens", 0) or (text_in + image_in)
    if not (text_in or image_in):
        image_in = tokens_in
    tokens_out = getattr(usage, "output_tokens", 0) or 0
    cost = (text_in * p["text_in"] + image_in * p["image_in"] + tokens_out * p["image_out"]) / 1_000_000
    return tokens_in, tokens_out, round(cost, 5)


log = logging.getLogger("openai_provider")
EXT = {"image/png": "png", "image/jpeg": "jpg", "image/webp": "webp"}


class OpenAIImageProvider(ImageProvider):
    name = "openai"

    def __init__(self):
        self.client = openai.OpenAI(
            api_key=settings.openai_api_key, timeout=settings.provider_timeout_seconds, max_retries=0
        )  # Celery owns retries

    def generate(self, req: GenerationRequest) -> GenerationResult:
        return self._edit(req, None)

    def generate_stream(self, req: GenerationRequest, on_partial: OnPartial) -> GenerationResult:
        return self._edit(req, on_partial if req.partial_images > 0 else None)

    def _edit(self, req: GenerationRequest, on_partial: OnPartial | None) -> GenerationResult:
        # The file name's extension and the mime type always agree (png / jpg / webp)
        # Reference-locked: the library photograph is the image being edited, so it goes first
        files = [("library.png", req.base_png, "image/png")] if req.base_png is not None else []
        files.append(("Apparel.png", req.Apparel_png, "image/png"))
        for i, ref in enumerate(req.reference_pngs):
            mime = req.reference_mimes[i] if i < len(req.reference_mimes) else "image/png"
            files.append((f"reference-{i}.{EXT[mime]}", ref, mime))
        kwargs = dict(
            model=req.model,
            image=[(name, io.BytesIO(data), mime) for name, data, mime in files],
            prompt=req.prompt,
            size=req.size,
            quality=req.quality,
            n=1,
        )
        if req.mask_png is not None:
            kwargs["mask"] = ("mask.png", io.BytesIO(req.mask_png), "image/png")
        start = time.perf_counter()
        first_partial_ms = None
        try:
            if on_partial is None:
                resp = self.client.images.edit(**kwargs)
                data, usage = resp.data[0], getattr(resp, "usage", None)
            else:
                data = usage = None
                for event in self.client.images.edit(**kwargs, stream=True, partial_images=req.partial_images):
                    if event.type == "image_edit.partial_image":
                        if first_partial_ms is None:
                            first_partial_ms = int((time.perf_counter() - start) * 1000)
                        try:  # a preview that fails to store never fails the generation
                            on_partial(event.partial_image_index, base64.b64decode(event.b64_json))
                        except Exception:
                            log.exception("partial image %s could not be stored", event.partial_image_index)
                    elif event.type == "image_edit.completed":
                        data, usage = event, getattr(event, "usage", None)
                if data is None:
                    raise ProviderError("Provider stream ended without an image")
        except (
            openai.RateLimitError,
            openai.APITimeoutError,
            openai.APIConnectionError,
            openai.InternalServerError,
        ) as exc:
            raise ProviderError(str(exc)) from exc
        except openai.APIStatusError as exc:  # 400 content policy, 401, 404 model not available...
            raise PermanentProviderError(f"{exc.status_code}: {exc.message}") from exc

        latency = int((time.perf_counter() - start) * 1000)
        if not getattr(data, "b64_json", None):
            raise ProviderError("Provider returned no image")
        tokens_in, tokens_out, cost = _cost(req.model, usage)
        return GenerationResult(
            image_png=base64.b64decode(data.b64_json),
            provider=self.name,
            model=req.model,
            tokens_in=tokens_in,
            tokens_out=tokens_out,
            cost_usd=cost,
            latency_ms=latency,
            meta={"revised_prompt": getattr(data, "revised_prompt", None)},
            first_partial_ms=first_partial_ms,
        )


@dataclass
class TextUsage:
    tokens_in: int
    tokens_out: int
    cost_usd: float
    latency_ms: int


def structured(
    *, model: str, system: str, content: str, name: str, schema: dict, images: list[bytes] = (), timeout: int = 30
) -> tuple[dict, TextUsage]:
    """One text answer that follows `schema` (Responses API, strict Structured Outputs), not stored by the provider.
    images: PNGs shown after the text. Callers still validate the answer."""
    parts = [{"type": "input_text", "text": content}]
    parts += [
        {"type": "input_image", "image_url": "data:image/png;base64," + base64.b64encode(png).decode()}
        for png in images
    ]
    client = openai.OpenAI(api_key=settings.openai_api_key, timeout=timeout, max_retries=0)
    start = time.perf_counter()
    try:
        resp = client.responses.create(
            model=model,
            input=[{"role": "system", "content": system}, {"role": "user", "content": parts}],
            text={"format": {"type": "json_schema", "name": name, "strict": True, "schema": schema}},
            reasoning={"effort": "low"},
            max_output_tokens=4000,
            store=False,
        )
    except (
        openai.RateLimitError,
        openai.APITimeoutError,
        openai.APIConnectionError,
        openai.InternalServerError,
    ) as exc:
        raise ProviderError(type(exc).__name__) from exc
    except openai.APIStatusError as exc:
        raise PermanentProviderError(f"{exc.status_code}: {exc.message}") from exc
    if resp.status != "completed" or not resp.output_text:  # cut off, or a refusal (no output text)
        raise PermanentProviderError(f"no usable answer ({resp.status})")
    try:
        data = json.loads(resp.output_text)
    except ValueError as exc:
        raise PermanentProviderError("the answer is not JSON") from exc
    tokens_in = getattr(resp.usage, "input_tokens", 0) or 0
    tokens_out = getattr(resp.usage, "output_tokens", 0) or 0
    p_in, p_out = TEXT_PRICES.get(model, TEXT_PRICES["default"])
    cost = round((tokens_in * p_in + tokens_out * p_out) / 1_000_000, 5)
    return data, TextUsage(tokens_in, tokens_out, cost, int((time.perf_counter() - start) * 1000))


def moderate_image(png: bytes) -> dict:
    """Returns {"flagged": bool, "categories": [...]}. Uses OpenAI's multimodal moderation model."""
    client = openai.OpenAI(api_key=settings.openai_api_key, timeout=60)
    url = "data:image/png;base64," + base64.b64encode(png).decode()
    try:
        res = client.moderations.create(
            model="omni-moderation-latest", input=[{"type": "image_url", "image_url": {"url": url}}]
        )
    except (
        openai.RateLimitError,
        openai.APITimeoutError,
        openai.APIConnectionError,
        openai.InternalServerError,
    ) as exc:
        raise ProviderError(str(exc)) from exc
    except openai.APIStatusError as exc:  # 401 expired/invalid key, 400...: retrying will not help
        raise PermanentProviderError(f"{exc.status_code}: {exc.message}") from exc
    r = res.results[0]
    cats = [k for k, v in r.categories.model_dump().items() if v]
    return {"flagged": bool(r.flagged), "categories": cats}


def moderate_text(text: str) -> dict:
    client = openai.OpenAI(api_key=settings.openai_api_key, timeout=30)
    try:
        res = client.moderations.create(model="omni-moderation-latest", input=text)
    except (
        openai.RateLimitError,
        openai.APITimeoutError,
        openai.APIConnectionError,
        openai.InternalServerError,
    ) as exc:
        raise ProviderError(str(exc)) from exc
    except openai.APIStatusError as exc:  # 401 expired/invalid key, 400...: retrying will not help
        raise PermanentProviderError(f"{exc.status_code}: {exc.message}") from exc
    r = res.results[0]
    return {"flagged": bool(r.flagged), "categories": [k for k, v in r.categories.model_dump().items() if v]}
