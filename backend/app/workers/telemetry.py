"""Cheap in-process timing collection; one durable write is made with the generation attempt."""

import json
import logging
import time
from contextlib import contextmanager

log = logging.getLogger("performance")


class Timings:
    def __init__(self, **dimensions):
        self.values: dict[str, int] = {}
        self.dimensions = {k: str(v) if v is not None else None for k, v in dimensions.items()}

    @contextmanager
    def stage(self, name: str):
        started = time.perf_counter()
        try:
            yield
        finally:
            self.values[name] = self.values.get(name, 0) + int((time.perf_counter() - started) * 1000)

    def set(self, name: str, value: int | float | None):
        if value is not None:
            self.values[name] = int(value)

    def emit(self, *, success: bool, **extra):
        log.info(
            json.dumps(
                {"event": "generation_performance", **self.dimensions, **extra, **self.values, "success": success},
                default=str,
                separators=(",", ":"),
            )
        )
