"""Reproducible Phase-1 timing benchmark.

  # 1. end-to-end: run a representative shoot through the live API + workers, then report its stage timings
  python -m app.scripts.benchmark_phase1 run --api http://localhost:8000 --images 4 [--json out.json]

  # 2. report an existing shoot from durable attempt lineage (generation_attempts.timings)
  python -m app.scripts.benchmark_phase1 report SHOOT_UUID [--json out.json]

  # 3. post-provider critical path, before vs after, on a provider-sized image against the configured object storage
  python -m app.scripts.benchmark_phase1 critical-path --repeat 15

  # compare two saved reports (same fixture, provider and settings)
  python -m app.scripts.benchmark_phase1 compare before.json after.json

`run` uses whichever provider the stack is configured with (mock unless OPENAI_API_KEY is set), so compare reports
only between runs with identical provider settings. Nothing here invents a baseline.
"""

import argparse
import io
import json
import statistics
import sys
import time
import uuid
from concurrent.futures import ThreadPoolExecutor

STAGES = (
    "queue_wait_ms",
    "storage_read_ms",
    "prompt_build_ms",
    "provider_generation_ms",
    "image_decode_ms",
    "segmentation_ms",
    "qa_ms",
    "image_encode_ms",
    "postprocess_ms",
    "storage_write_ms",
    "candidate_upload_wait_ms",
    "provider_to_preview_ms",
    "first_preview_ms",
    "shoot_total_ms",
)


def percentile(values: list[int], p: float):
    if not values:
        return None
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, round((len(ordered) - 1) * p))]


def summarise(values: list[int]) -> dict:
    return {
        "n": len(values),
        "p50": percentile(values, 0.50),
        "p95": percentile(values, 0.95),
        "p99": percentile(values, 0.99),
        "mean": round(statistics.mean(values), 1) if values else None,
    }


def report(shoot_id: uuid.UUID) -> dict:
    from sqlalchemy import select

    from app.db.models import GenerationAttempt, Shoot
    from app.db.session import sync_session

    with sync_session() as db:
        shoot = db.get(Shoot, shoot_id)
        if not shoot:
            raise SystemExit(f"shoot {shoot_id} not found")
        selected = list(
            db.scalars(
                select(GenerationAttempt).where(
                    GenerationAttempt.shoot_id == shoot_id, GenerationAttempt.selected.is_(True)
                )
            )
        )
        all_attempts = db.scalars(select(GenerationAttempt).where(GenerationAttempt.shoot_id == shoot_id)).all()
        perf = shoot.performance or {}
        result = {
            "shoot_id": str(shoot_id),
            "trace_id": str(shoot.trace_id),
            "status": shoot.status,
            "outputs": len(selected),
            "provider_attempts": len(all_attempts),
            "provider": sorted({a.provider for a in all_attempts}),
            "shoot_first_preview_ms": perf.get("first_preview_ms"),
            "shoot_total_ms": perf.get("shoot_total_ms"),
            "stages_ms": {},
        }
    for stage in STAGES:
        result["stages_ms"][stage] = summarise([int(a.timings[stage]) for a in selected if stage in (a.timings or {})])
    return result


def run(api: str, images: int, timeout: float) -> dict:
    """Sign up a throwaway workspace, upload the fixture garment, run one shoot and wait for it."""
    import httpx

    from app.core.config import settings

    fixture = _fixture_garment()
    with httpx.Client(base_url=api.rstrip("/"), timeout=60) as c:
        email = f"bench-{uuid.uuid4().hex[:10]}@example.com"
        r = c.post("/v1/auth/signup", json={"email": email, "password": "benchmark-pass-1", "brand_name": "Bench"})
        r.raise_for_status()
        h = {"Authorization": f"Bearer {r.json()['access_token']}"}
        signed = c.post(
            "/v1/uploads/sign", headers=h, json={"files": [{"content_type": "image/jpeg", "size": len(fixture)}]}
        ).json()[0]
        url = signed["url"]
        if not url.startswith("http"):
            base = settings.public_api_base.rstrip("/")
            url = url[len(base) :] if base and url.startswith(base) else url
            c.put(url, content=fixture, headers={"Content-Type": "image/jpeg"}).raise_for_status()
        else:
            httpx.put(url, content=fixture, headers={"Content-Type": "image/jpeg"}).raise_for_status()
        g = c.post(
            "/v1/Apparels",
            headers=h,
            json={"name": "Benchmark shirt", "category": "shirt", "source_keys": [signed["key"]]},
        ).json()
        _wait(lambda: c.get(f"/v1/Apparels/{g['id']}", headers=h).json()["status"] in ("ready", "rejected"), timeout)
        preset = next(p for p in c.get("/v1/presets", headers=h).json() if p["slug"] == "studio-white")
        started = time.perf_counter()
        shoot = c.post(
            "/v1/shoots",
            headers={**h, "Idempotency-Key": f"bench-{uuid.uuid4().hex}"},
            json={"Apparel_id": g["id"], "preset_id": preset["id"], "num_images": images},
        )
        shoot.raise_for_status()
        sid = shoot.json()["id"]
        first_visible = None
        deadline = time.time() + timeout
        while time.time() < deadline:
            s = c.get(f"/v1/shoots/{sid}", headers=h).json()
            if first_visible is None and any(o.get("image_url") for o in s["outputs"]):
                first_visible = int((time.perf_counter() - started) * 1000)
            if s["status"] in ("done", "failed"):
                break
            time.sleep(0.25)
        wall = int((time.perf_counter() - started) * 1000)
    result = report(uuid.UUID(sid))
    result["client_observed"] = {
        "first_image_visible_ms": first_visible,
        "shoot_wall_ms": wall,
        "poll_interval_ms": 250,
    }
    return result


def critical_path(repeat: int) -> dict:
    """Provider result -> protected preview persisted, comparing the pre-Phase-1 path (raw upload, preview + display
    render, 3 sequential PUTs) with the Phase-1 path (candidate upload overlapped with preview render, display after
    KEEP). Uses the real renderers and the configured object storage; no provider call."""
    from app.ai import imaging, protection
    from app.core import storage
    from app.core.config import settings

    raw = _provider_sized_png(settings.image_size)
    ws, sid, oid, owner = uuid.uuid4(), uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    written: list[str] = []

    def put(key, data, ct="image/png"):
        storage.put_bytes(key, data, ct)
        written.append(key)

    def legacy():
        put(storage.output_key(ws, sid, 0), raw)  # raw output object
        preview = protection.render_preview(raw, mark=protection.payload(oid, owner))
        display, ct, ext = protection.render_display(raw)
        put(storage.preview_key(ws, sid, 0), preview, "image/jpeg")
        put(storage.display_key(ws, sid, 0, ext), display, ct)

    def phase1():
        with ThreadPoolExecutor(max_workers=1) as pool:
            upload = pool.submit(put, storage.candidate_key(ws, sid, oid, uuid.uuid4()), raw)
            preview = protection.render_preview(raw, mark=protection.payload(oid, owner))
            put(storage.preview_key(ws, sid, 0), preview, "image/jpeg")
            upload.result()

    imaging.load(raw)  # warm imports/caches outside the timed region
    legacy()
    phase1()
    timings = {"legacy": [], "phase1": []}
    try:
        for _ in range(repeat):  # interleaved so storage/CPU drift affects both equally
            for name, fn in (("legacy", legacy), ("phase1", phase1)):
                t = time.perf_counter()
                fn()
                timings[name].append(int((time.perf_counter() - t) * 1000))
    finally:
        for key in written:
            try:
                storage.delete_key(key)
            except Exception:
                pass
    out = {"image_size": settings.image_size, "raw_bytes": len(raw), "repeat": repeat}
    out.update({k: summarise(v) for k, v in timings.items()})
    if out["legacy"]["p50"]:
        out["p50_reduction_pct"] = round(100 * (1 - out["phase1"]["p50"] / out["legacy"]["p50"]), 1)
    return out


def compare(before: dict, after: dict) -> dict:
    rows = {}
    for stage in STAGES:
        b = (before.get("stages_ms", {}).get(stage) or {}).get("p50")
        a = (after.get("stages_ms", {}).get(stage) or {}).get("p50")
        if b is not None or a is not None:
            rows[stage] = {
                "before_p50": b,
                "after_p50": a,
                "delta": (a - b) if a is not None and b is not None else None,
            }
    return rows


def _wait(pred, timeout: float) -> None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if pred():
            return
        time.sleep(0.5)
    raise SystemExit("timed out")


def _fixture_garment() -> bytes:
    from PIL import Image, ImageDraw

    img = Image.new("RGB", (1200, 1600), (240, 240, 238))
    d = ImageDraw.Draw(img)
    d.rectangle([240, 240, 960, 1360], fill=(20, 40, 120))
    d.rectangle([240, 720, 960, 800], fill=(250, 250, 250))
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=92)
    return buf.getvalue()


def _provider_sized_png(size: str) -> bytes:
    """Deterministic, photo-like (non-trivially compressible) image at the provider output size."""
    import numpy as np
    from PIL import Image

    w, h = (int(v) for v in size.split("x"))
    rng = np.random.default_rng(7)
    y, x = np.mgrid[0:h, 0:w]
    base = np.stack([(x * 255 // w), (y * 255 // h), ((x + y) * 255 // (w + h))], axis=-1).astype(np.int16)
    noise = rng.integers(-18, 18, size=base.shape, dtype=np.int16)
    img = Image.fromarray(np.clip(base + noise, 0, 255).astype(np.uint8))
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


def main():
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="cmd")
    p_report = sub.add_parser("report")
    p_report.add_argument("shoot_id", type=uuid.UUID)
    p_run = sub.add_parser("run")
    p_run.add_argument("--api", default="http://localhost:8000")
    p_run.add_argument("--images", type=int, default=4)
    p_run.add_argument("--timeout", type=float, default=900)
    p_cp = sub.add_parser("critical-path")
    p_cp.add_argument("--repeat", type=int, default=15)
    p_cmp = sub.add_parser("compare")
    p_cmp.add_argument("before")
    p_cmp.add_argument("after")
    for p in (p_report, p_run, p_cp):
        p.add_argument("--json", help="also write the result to this file")
    # backwards compatible: `benchmark_phase1 SHOOT_UUID`
    argv = sys.argv[1:]
    if argv and argv[0] not in ("report", "run", "critical-path", "compare", "-h", "--help"):
        argv = ["report", *argv]
    args = parser.parse_args(argv)
    if args.cmd == "report":
        data = report(args.shoot_id)
    elif args.cmd == "run":
        data = run(args.api, args.images, args.timeout)
    elif args.cmd == "critical-path":
        data = critical_path(args.repeat)
    elif args.cmd == "compare":
        with open(args.before) as b, open(args.after) as a:
            data = compare(json.load(b), json.load(a))
    else:
        parser.print_help()
        return
    print(json.dumps(data, indent=2))
    if getattr(args, "json", None):
        with open(args.json, "w") as f:
            json.dump(data, f, indent=2)


if __name__ == "__main__":
    main()
