"""Optional vision-model reader for garment details that geometry cannot establish: fastenings, pockets, collar type,
logos, prints, cuffs. Two uses: read the uploaded garment once (attributes with confidence and visibility), and
compare each output with the upload (one verdict per aspect).

OFF unless settings.garment_vision_model names a model: every call is paid, and its accuracy on this task has not been
measured yet. When it is off, or a call fails, the checks it owns are UNKNOWN, which blocks acceptance. It never
overrides a deterministic FAIL: its checks are separate entries in the report.
"""

import base64
import json
import logging
import time
from dataclasses import dataclass, field

from app.contracts.quality import QAVerdict, QualityCheck
from app.core.config import settings
from app.quality import checks, structure

log = logging.getLogger("inspector")
PRODUCER = "quality.inspector@1"

# check name -> (failure code, what the model is asked to compare)
ASPECTS = {
    "garment_category": (checks.GARMENT_CATEGORY_MISMATCH, "kind of garment (T-shirt, hoodie, jacket, trousers ...)"),
    "garment_construction": (
        checks.GARMENT_CONSTRUCTION_MISMATCH,
        "front opening and fastening (zip stays a zip, buttons stay buttons), pockets (count and place), hood, "
        "garment length, drawstrings",
    ),
    "garment_collar": (checks.COLLAR_MISMATCH, "collar and neckline type, shape and colour"),
    "garment_cuffs": (checks.CUFF_MISMATCH, "cuffs and hem construction, where they are in view"),
    "garment_external_details": (
        checks.LOGO_MISMATCH,
        "external logos, prints, patches and embroidery: wording, design, place and size",
    ),
    "garment_occlusion": (
        checks.UNNATURAL_OCCLUSION,
        "the garment sits naturally on the body: no extra or missing arms or hands, no cloth over a hand, no skin "
        "through solid cloth",
    ),
}
NOT_READ = "Not verified: this needs a person or the vision inspector, which is not enabled"


@dataclass
class Usage:
    calls: int = 0
    tokens_in: int = 0
    tokens_out: int = 0
    latency_ms: int = 0
    errors: list[str] = field(default_factory=list)

    @property
    def cost_usd(self) -> float:
        return round((self.tokens_in * settings.garment_vision_usd_per_mtok_in
                      + self.tokens_out * settings.garment_vision_usd_per_mtok_out) / 1e6, 5)  # fmt: skip


def enabled() -> bool:
    return bool(settings.garment_vision_model) and not settings.use_mock_ai


def _object(props: dict) -> dict:
    return {"type": "object", "properties": props, "required": list(props), "additionalProperties": False}


def _ask(text: str, images: list[bytes], name: str, schema: dict, usage: Usage) -> dict:
    import openai

    client = openai.OpenAI(api_key=settings.openai_api_key, timeout=90, max_retries=1)
    content = [{"type": "text", "text": text}]
    for png in images:
        url = "data:image/png;base64," + base64.b64encode(png).decode()
        content.append({"type": "image_url", "image_url": {"url": url}})
    start = time.perf_counter()
    r = client.chat.completions.create(
        model=settings.garment_vision_model,
        messages=[{"role": "user", "content": content}],
        response_format={"type": "json_schema", "json_schema": {"name": name, "strict": True, "schema": schema}},
    )
    usage.calls += 1
    usage.latency_ms += int((time.perf_counter() - start) * 1000)
    usage.tokens_in += getattr(r.usage, "prompt_tokens", 0) or 0
    usage.tokens_out += getattr(r.usage, "completion_tokens", 0) or 0
    return json.loads(r.choices[0].message.content)


READ_PROMPT = (
    "You catalogue garments. Describe only the garment in this product photo. For every attribute give the value, "
    "your confidence (0 to 1) and whether the relevant part is visible, partial or not_visible. Use null when the "
    "photo does not show it: never infer a detail from what such garments usually have. internal_label means a "
    "brand, size or care label on the INSIDE of the garment (for example inside the collar). pockets: count and place. "
    "external_branding: each logo, print or embroidery on the OUTSIDE, with its wording and place."
)


def read_product(png: bytes, usage: Usage) -> dict:
    """{attribute: {value, confidence, visibility}}; {} when disabled or the call failed."""
    if not enabled():
        return {}
    props = {}
    for name in structure.ATTRIBUTES:
        choices = structure.CHOICES.get(name)
        value = {"type": ["string", "null"]} if choices is None else {"type": ["string", "null"],
                                                                      "enum": [*choices, None]}  # fmt: skip
        props[name] = _object({
            "value": value, "confidence": {"type": "number"},
            "visibility": {"type": "string", "enum": ["visible", "partial", "not_visible"]},
        })  # fmt: skip
    try:
        found = _ask(READ_PROMPT, [png], "garment", _object(props), usage)
    except Exception as exc:  # the garment stays usable: these attributes are simply not established
        log.warning("garment inspection failed: %s", exc)
        usage.errors.append(str(exc)[:300])
        return {}
    return {k: v for k, v in found.items() if k in structure.ATTRIBUTES and isinstance(v, dict)}


COMPARE_PROMPT = (
    "Image 1 is a product photo of a garment. Image 2 is a generated photo of a person who should be wearing exactly "
    "that garment. Compare the garment aspect by aspect. mismatch = you can see a difference. match = you can see the "
    "part in both images and it agrees. cannot_tell = it is hidden, cropped, too small or unclear; never guess. A "
    "part hidden by the pose, a fold or the frame is cannot_tell, not a mismatch, and a label inside the product's "
    "collar is supposed to be hidden in image 2. Aspects:\n"
)


def unverified(reason: str = NOT_READ) -> list[QualityCheck]:
    return [QualityCheck(n, QAVerdict.UNKNOWN, True, reason, producer=PRODUCER) for n in ASPECTS]


def compare(product_png: bytes, output_png: bytes, usage: Usage) -> list[QualityCheck]:
    if not enabled():
        return unverified()
    aspect = _object({"verdict": {"type": "string", "enum": ["match", "mismatch", "cannot_tell"]},
                      "reason": {"type": "string"}})  # fmt: skip
    text = COMPARE_PROMPT + "\n".join(f"- {n}: {what}" for n, (_, what) in ASPECTS.items())
    try:
        found = _ask(text, [product_png, output_png], "comparison", _object(dict.fromkeys(ASPECTS, aspect)), usage)
    except Exception as exc:
        log.warning("output inspection failed: %s", exc)
        usage.errors.append(str(exc)[:300])
        return unverified("Not verified: the vision inspector did not answer")
    out = []
    for name, (code, _) in ASPECTS.items():
        a = found.get(name) or {}
        verdict = {"match": QAVerdict.PASS, "mismatch": QAVerdict.FAIL}.get(a.get("verdict"), QAVerdict.UNKNOWN)
        reason = "" if verdict == QAVerdict.PASS else str(a.get("reason") or "Could not be seen")[:300]
        out.append(QualityCheck(name, verdict, True, reason, producer=f"{PRODUCER}:{settings.garment_vision_model}",
                                code=code if verdict == QAVerdict.FAIL else ""))  # fmt: skip
    return out
