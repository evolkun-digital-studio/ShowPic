"""Development only: run Celery and restart it whenever the mounted code changes.

    python -m app.scripts.dev_worker -A app.workers.celery_app worker ...      (arguments go to `celery`)

Celery imports the code once and never reloads it, so a worker started before a commit silently runs the old pipeline
while the api and the repo agree the new feature exists (2026-12-29: back photos were stored but never analysed).
.json is watched too: the style library is cached at import.

- A restart is a warm shutdown: running tasks finish first (up to STOP_TIMEOUT), so an edit never kills a paid
  generation. Until they finish the worker takes no new tasks.
- If Celery exits by itself (a syntax error in an edit, out of memory) it is started again, as compose did before.
- watchfiles is what uvicorn --reload uses, so this needs no extra dependency. It polls under WSL, where bind mounts
  from Windows send no file events.
"""

import logging
import signal
import subprocess
import sys
from pathlib import Path

from watchfiles import PythonFilter, watch

log = logging.getLogger("dev_worker")
CODE = Path(__file__).resolve().parents[1]  # backend/app
STOP_TIMEOUT = 600  # seconds; a task killed after this is recovered by its output lease (maintenance.sweep)


def stop(proc: subprocess.Popen) -> None:
    if proc.poll() is not None:
        return
    proc.terminate()  # SIGTERM = Celery warm shutdown
    try:
        proc.wait(STOP_TIMEOUT)
    except subprocess.TimeoutExpired:
        log.warning("Celery did not stop within %s s, killing it", STOP_TIMEOUT)
        proc.kill()
        proc.wait()


def main(args: list[str]) -> None:
    logging.basicConfig(level=logging.INFO, format="[%(asctime)s: %(levelname)s/dev_worker] %(message)s")
    logging.getLogger("watchfiles").setLevel(logging.WARNING)
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))  # `docker stop`: leave through the finally below
    proc: subprocess.Popen | None = None
    try:
        # Yields an empty set every rust_timeout ms. The first start waits for one, so the watcher is already running
        # and an edit made while Celery imports is not missed.
        for changes in watch(
            CODE, watch_filter=PythonFilter(extra_extensions=(".json",)), rust_timeout=2000, yield_on_timeout=True
        ):
            if changes and proc:
                files = sorted({str(Path(path).relative_to(CODE)) for _, path in changes})
                log.warning("code changed, restarting Celery after running tasks finish: %s", ", ".join(files[:10]))
                stop(proc)
            elif proc and proc.poll() is None:
                continue
            elif proc:
                log.error("Celery exited with code %s, starting it again", proc.returncode)
            proc = subprocess.Popen(["celery", *args])
    finally:
        if proc:
            stop(proc)


if __name__ == "__main__":
    main(sys.argv[1:])
