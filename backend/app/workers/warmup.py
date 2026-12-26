"""Warm a fresh worker, so the first customer of the process does not pay for the cold start.

Everything here is work that is cached for the life of the process anyway: the ONNX segmentation session the QA
checks need, and, per library photograph, the re-encoded master PNG and the prepared body geometry. Measured on
2026-12-26, input_prep_ms for a reference-locked image was 0.9-2 s on a warm worker and 12-191 s on a cold one;
the provider call itself is a steady 31-44 s, so the cold start was most of the worst waits.

It runs in ONE background thread off the worker_ready signal in app.workers.tasks: the worker takes tasks
immediately, and a task that gets there first simply does the same work itself (every cache below is process-local
and safe to fill twice). The steps run one after another, never in parallel - each segmentation model is about a
gigabyte resident and this container has roughly 5.7 GB, so two loading at once has run it out of memory.
"""

import logging
import threading
import time

from PIL import Image

from app.core.config import settings

log = logging.getLogger(__name__)


def warm() -> None:
    """Fill the per-process caches. Never raises: a worker that cannot warm up still works, only slower."""
    started = time.perf_counter()
    done = []
    for step, fn in (("garment model", _warm_structure), ("segmentation", _warm_segmentation),
                     ("library", _warm_library)):  # fmt: skip
        try:
            t = time.perf_counter()
            fn()
            done.append(f"{step} {int((time.perf_counter() - t) * 1000)} ms")
        except Exception:  # noqa: BLE001 - warming is best-effort by design
            log.warning("worker warm-up step %s failed", step, exc_info=True)
    log.info("worker warm-up: %s (%d ms total)", ", ".join(done) or "nothing",
             int((time.perf_counter() - started) * 1000))  # fmt: skip


def _warm_structure() -> None:
    """The product-matting model the first garment upload needs (app.quality.structure.warm_up)."""
    from app.quality import structure

    structure.warm_up()


def _warm_segmentation() -> None:
    """Load the cloth-segmentation model (~1.2 GB resident) and run it once, as the QA checks will."""
    from app.ai import imaging

    imaging.cloth_masks(Image.new("RGB", (320, 480), "white"))


def _warm_library() -> None:
    """Re-encode each library master and load the body geometry of every annotated photograph."""
    from app.ai import style_library
    from app.locked import regions

    for entry in style_library.load_library():
        style_library.library_png(entry)
        regions.load_body(entry["id"])


def start() -> None:
    """Warm in the background, from the single worker_ready hook in app.workers.tasks."""
    if settings.worker_warmup:
        threading.Thread(target=warm, name="warmup", daemon=True).start()
