"""Phase 2 post-generation work: EXCLUSIVE finishing and shadow fidelity. Both are flag-gated and failure-isolated.

Enqueued through the transactional outbox in the same transaction that commits the selected candidate
(pipeline.generate_output), so they run only for committed outputs and never on the generation critical path.
Neither task ever writes Output.status, image_key, preview_key or qa_*: the raw candidate and the user's access to it
are untouched whatever happens here. Failures are logged and recorded; they are not retried into a loop.
"""

import logging
import time
import uuid

from app.ai import imaging
from app.core import storage
from app.core.config import settings
from app.db.models import Apparel, GenerationAttempt, Output, Shoot
from app.db.session import sync_session
from app.workers import artifacts

log = logging.getLogger("visual")

FINISH_KIND = "aesthetic_finish"
FIDELITY_KIND = "fidelity_scores"
FIDELITY_SHADOW_VERSION = "fidelity-shadow-v1"
CLOTH_MASK_VERSION = "cloth-seg-v1"  # rembg u2net_cloth_seg via imaging.output_Apparel_mask


def finished_key(workspace_id, shoot_id, output_id, preset_version: str, params_hash: str, sha: str, ext: str):
    return f"ws/{workspace_id}/finished/{shoot_id}/{output_id}/{preset_version}-{params_hash}-{sha[:12]}{ext}"


def enqueue(db, output: Output, attempt_id) -> list[str]:
    """Outbox rows for the enabled Phase 2 jobs (call inside the transaction that commits the output)."""
    from app.workers import outbox

    keys = []
    payload = {"output_id": str(output.id), "attempt_id": str(attempt_id)}
    if settings.aesthetic_finishing_enabled:
        key = f"visual.finish_output:{output.id}:{attempt_id}"
        outbox.add(db, workspace_id=output.workspace_id, job_type="visual.finish_output", payload=payload,
                   queue="postprocess-exports", logical_key=key)
        keys.append(key)
    if settings.fidelity_v2_enabled:
        key = f"visual.fidelity_shadow:{output.id}:{attempt_id}"
        outbox.add(db, workspace_id=output.workspace_id, job_type="visual.fidelity_shadow", payload=payload,
                   queue="analysis-vision-qa", logical_key=key)
        keys.append(key)
    return keys


def _load_context(output_id: uuid.UUID, attempt_id: uuid.UUID):
    with sync_session() as db:
        out = db.get(Output, output_id)
        attempt = db.get(GenerationAttempt, attempt_id)
        if out is None or attempt is None or attempt.output_id != out.id or not attempt.candidate_key:
            return None
        shoot = db.get(Shoot, out.shoot_id)
        apparel = db.get(Apparel, shoot.Apparel_id) if shoot else None
        return {
            "workspace_id": out.workspace_id, "shoot_id": out.shoot_id, "output_id": out.id,
            "attempt_id": attempt.id, "candidate_key": attempt.candidate_key,
            "garment_id": apparel.id if apparel else None,
            "garment_key": apparel.clean_key if apparel else None,
            "category": apparel.category if apparel else None,
        }


# ---------------------------------------------------------------- EXCLUSIVE finishing
def finish_output(output_id: uuid.UUID, attempt_id: uuid.UUID) -> str:
    from app.ai.aesthetic import exclusive

    if not settings.aesthetic_finishing_enabled:
        return "disabled"
    ctx = _load_context(output_id, attempt_id)
    if ctx is None:
        return "missing"
    raw_bytes = storage.get_bytes(ctx["candidate_key"])
    sha = artifacts.digest(raw_bytes)
    params = exclusive.DEFAULT
    version = f"{exclusive.PRESET_VERSION}:{exclusive.params_hash(params)}"
    identity = dict(workspace_id=ctx["workspace_id"], entity_type="generation_attempt", entity_id=ctx["attempt_id"],
                    kind=FINISH_KIND, input_hash=sha, algorithm_version=version,
                    preprocessing_version=exclusive.PROCESSING_VERSION, mask_version=CLOTH_MASK_VERSION)
    if artifacts.find_entity(**identity):
        return "cached"
    image = imaging.load(raw_bytes)
    mask, mask_source = imaging.output_Apparel_mask(image, ctx["category"])
    finished, report = exclusive.finish(image, mask if mask_source == "cloth_seg" else None, input_sha256=sha,
                                        max_garment_delta_e=settings.aesthetic_max_garment_delta_e)
    png = imaging.to_png(finished)
    started = time.perf_counter()
    full_key = finished_key(ctx["workspace_id"], ctx["shoot_id"], ctx["output_id"], exclusive.PRESET_VERSION,
                            exclusive.params_hash(params), sha, ".png")
    ig_key = full_key[:-4] + ".ig.jpg"
    storage.put_bytes(full_key, png)
    storage.put_bytes(ig_key, exclusive.encode_jpeg(exclusive.instagram_portrait(finished, mask)),
                      content_type="image/jpeg")
    report.update({"mask_source": mask_source, "instagram_key": ig_key, "source_key": ctx["candidate_key"],
                   "output_sha256": artifacts.digest(png), "storage_ms": int((time.perf_counter() - started) * 1000)})
    artifacts.put_entity(**identity, object_key=full_key, payload=report)
    if not report["within_limit"]:
        log.warning("EXCLUSIVE could not keep garment colour within limit for output %s: %s", output_id,
                    report["garment_shift"]["max_weighted_delta_e"])
    return "finished"


# ---------------------------------------------------------------- shadow fidelity
def _model_signals(registry) -> list[str]:
    from app.ai.fidelity import signals

    names = ["texture"]
    for name, signal in signals.SIGNALS.items():
        if signal.models and all(registry.enabled(m) for m in signal.models):
            names.append(name)
    return names


def _persist_vectors(ctx, src_view, src_sha, src_mask_version, gen_view, gen_sha, gen_mask_version, models):
    """Global embeddings (and DINO patch grids) as versioned vector artifacts. Unpinned models are not persisted."""
    from app.vision.base import UnpinnedModel

    targets = (("garment", ctx["garment_id"], src_view, src_sha, src_mask_version),
               ("generation_attempt", ctx["attempt_id"], gen_view, gen_sha, gen_mask_version))
    for entity_type, entity_id, view, sha, mask_version in targets:
        for (feature, key), value in view.cache.items():
            model = models.get(key)
            if model is None or entity_id is None:
                continue
            try:
                arrays = {"embedding": value} if feature == "embed" else {"global": value.global_,
                                                                           "patches": value.patches}
                for kind, array in arrays.items():
                    if array is None:
                        continue
                    ident = artifacts.ml_identity(model.metadata(), "embed" if kind == "embedding" else kind,
                                                  mask_version=mask_version)
                    if artifacts.find_entity(workspace_id=ctx["workspace_id"], entity_type=entity_type,
                                             entity_id=entity_id, kind=kind, input_hash=sha, **ident):
                        continue
                    extra = {"grid": list(value.grid)} if kind == "patches" else None
                    artifacts.put_vector(workspace_id=ctx["workspace_id"], entity_type=entity_type,
                                         entity_id=entity_id, kind=kind, input_hash=sha, identity=ident,
                                         array=array, model_meta=model.metadata(), extra=extra)
            except UnpinnedModel:
                continue
            except Exception:  # storage/DB hiccup: scores are still recorded
                log.warning("could not persist %s vectors for %s %s", key, entity_type, entity_id, exc_info=True)


def fidelity_shadow(output_id: uuid.UUID, attempt_id: uuid.UUID, *, registry=None) -> str:
    """Per-component fidelity scores for the selected candidate, stored on the generation attempt. Never gates."""
    from app.ai.fidelity import signals
    from app.vision.base import UnpinnedModel

    if not settings.fidelity_v2_enabled:
        return "disabled"
    if registry is None:
        from app.vision import registry
    ctx = _load_context(output_id, attempt_id)
    if ctx is None or not ctx["garment_key"]:
        return "missing"
    gen_bytes = storage.get_bytes(ctx["candidate_key"])
    src_bytes = artifacts.object_bytes(ctx["garment_key"])
    src_sha, gen_sha = artifacts.digest(src_bytes), artifacts.digest(gen_bytes)
    names = _model_signals(registry)
    src_view = signals.prepare_source(imaging.load(src_bytes))
    gen_view = signals.prepare_generated(imaging.load(gen_bytes), ctx["category"])
    gen_mask_version = f"{CLOTH_MASK_VERSION}+{signals.CROP_VERSION}"
    src_mask_version = f"border-baseline-v1+{signals.CROP_VERSION}"

    # Reuse cached source features (deterministic per garment image + model identity).
    loaded_models = {}
    for name in names:
        for key in signals.SIGNALS[name].models:
            model = registry.try_get(key)
            if model is None:
                continue
            loaded_models[key] = model
            try:
                ident = artifacts.ml_identity(model.metadata(), "embed", mask_version=src_mask_version)
            except UnpinnedModel:
                continue
            row = artifacts.find_entity(workspace_id=ctx["workspace_id"], entity_type="garment",
                                        entity_id=ctx["garment_id"], kind="embedding", input_hash=src_sha, **ident)
            if row is not None and "extract_features" not in model.spec.capabilities:
                src_view.cache[("embed", key)] = artifacts.load_vector(row)

    components, latency, errors = signals.run_signals(names, src_view, gen_view, {"registry": registry})

    # Persist embeddings: source on the garment, generated on the generation attempt.
    _persist_vectors(ctx, src_view, src_sha, src_mask_version, gen_view, gen_sha, gen_mask_version, loaded_models)

    model_meta = {k: m.metadata() for k, m in loaded_models.items()}
    version_hash = artifacts.digest(repr(sorted((k, v.get("revision")) for k, v in model_meta.items())).encode())[:12]
    artifacts.put_entity(
        workspace_id=ctx["workspace_id"], entity_type="generation_attempt", entity_id=ctx["attempt_id"],
        kind=FIDELITY_KIND, input_hash=gen_sha, algorithm_version=f"{FIDELITY_SHADOW_VERSION}:{version_hash}",
        preprocessing_version=signals.CROP_VERSION, mask_version=gen_mask_version,
        payload={"mode": "shadow", "components": components, "latency_ms": latency, "errors": errors,
                 "signals": names, "models": model_meta, "source_sha256": src_sha,
                 "garment_id": str(ctx["garment_id"]), "mask_source": gen_view.mask_source},
    )
    return "scored" if not errors else "partial"
