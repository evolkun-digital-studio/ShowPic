"""Development only: run Celery and restart it whenever the mounted code changes.

    python -m app.scripts.dev_worker -A app.workers.celery_app worker ...      (arguments go to `celery`)

Celery imports the code once and never reloads it, so a worker started before a commit silently runs the old pipeline
while the api and the repo agree the new feature exists (2026-12-29: back photos were stored but never analysed).
.json is watched too: the style library is cached at import.

- A restart is a warm shutdown: running tasks finish first (up to STOP_TIMEOUT), so an edit never kills a paid
  generation. Until they finish the worker takes no new tasks.
- If Celery exits by itself (a syntax error in an edit, out of memory) it is started again, as compose did before.
- A failing watcher never takes Celery down. Reading a Windows bind mount needs 64 KB blocks of contiguous memory in
  the Docker VM; when its memory is fragmented the read fails with "Cannot allocate memory" although gigabytes are
  free (2027-01-01: 19 container restarts in a day). The watcher is started again, and edits made in between are found
  by comparing file times.
- watchfiles is what uvicorn --reload uses, so this needs no extra dependency. It polls under WSL, where bind mounts
  from Windows send no file events.
"""

import logging
import signal
import subprocess
import sys
import time
from collections.abc import Iterator
from pathlib import Path

from watchfiles import PythonFilter, watch

log = logging.getLogger("dev_worker")
CODE = Path(__file__).resolve().parents[1]  # backend/app
POLL_MS = 1000  # every poll reads the whole mounted folder, so not more often than an edit needs
RETRY_SECONDS = 5  # after a failed watch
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


def file_times() -> dict[str, int]:
    return {str(p): p.stat().st_mtime_ns for ext in ("*.py", "*.json") for p in CODE.rglob(ext)}


def changed_files() -> Iterator[set[str]]:
    """The changed files, or an empty set about every 2 s. Survives errors of the watcher and of the mount."""
    seen: dict[str, int] | None = None  # file times when the last change was reported
    while True:
        try:
            before, seen = seen, file_times()
            missed = {p for p in seen.keys() | before.keys() if seen.get(p) != before.get(p)} if before else set()
            if missed:
                yield missed
            # Yields an empty set every rust_timeout ms. Celery is first started on one, so the watcher is already
            # running and an edit made while Celery imports is not missed.
            for changes in watch(
                CODE,
                watch_filter=PythonFilter(extra_extensions=(".json",)),
                rust_timeout=2000,
                yield_on_timeout=True,
                poll_delay_ms=POLL_MS,
            ):
                if changes:
                    seen = file_times()
                yield {path for _, path in changes}
            return  # the watcher was asked to stop
        except (RuntimeError, OSError) as exc:  # watchfiles reports its internal errors as RuntimeError
            log.warning("watching the code failed (%s), trying again in %s s; Celery keeps running", exc, RETRY_SECONDS)
            yield set()
            time.sleep(RETRY_SECONDS)


def main(args: list[str]) -> None:
    logging.basicConfig(level=logging.INFO, format="[%(asctime)s: %(levelname)s/dev_worker] %(message)s")
    logging.getLogger("watchfiles").setLevel(logging.WARNING)
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))  # `docker stop`: leave through the finally below
    proc: subprocess.Popen | None = None
    try:
        for changes in changed_files():
            if changes and proc:
                files = sorted({str(Path(path).relative_to(CODE)) for path in changes})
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
