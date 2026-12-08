"""Model router: every AI call goes through here, so switching providers is a config change.

Routes map to an ordered list of (provider, model). The pipeline tries them in order on
temporary failures. Add Nano Banana / FASHN try-on providers by implementing ImageProvider
and appending them to the route.
"""

from functools import lru_cache

from app.ai.providers.base import ImageProvider
from app.ai.providers.mock import MockProvider
from app.core.config import settings


@lru_cache
def _provider(name: str) -> ImageProvider:
    if name == "openai":
        from app.ai.providers.openai_provider import OpenAIImageProvider

        return OpenAIImageProvider()
    return MockProvider()


def route(name: str) -> list[tuple[ImageProvider, str]]:
    if settings.use_mock_ai:
        return [(_provider("mock"), "mock-1")]
    routes = {
        "final": [("openai", settings.image_model_final)],
        "preview": [("openai", settings.image_model_preview)],
    }
    return [(_provider(p), m) for p, m in routes.get(name, routes["final"])]
