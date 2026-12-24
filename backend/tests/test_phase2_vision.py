"""Phase 2A foundation + EXCLUSIVE V1: model registry, artifact identity, benchmark schema/metrics, signals, shadow
fidelity, aesthetic finishing. No test downloads a model: every model is a fake behind the real registry."""

import hashlib
import json
import threading
import uuid
from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image
from sqlalchemy import select

from app.ai.aesthetic import exclusive
from app.ai.fidelity import metrics as fm
from app.ai.fidelity import signals
from app.ai.fidelity.benchmark import load_pairs
from app.core import storage
from app.core.config import Settings, settings
from app.db.models import GenerationAttempt, JobOutbox, Output, VersionedArtifact
from app.db.session import sync_session
from app.vision import catalog
from app.vision.base import (
    BaseModel,
    CapabilityMissing,
    Features,
    ModelDisabled,
    ModelSpec,
    Registry,
    UnknownModel,
    UnpinnedModel,
    artifact_version,
    model_metadata,
)
from app.workers import artifacts, visual
from tests.conftest import signup
from tests.test_flow import ready_Apparel
from tests.test_phase1 import new_shoot

aio = pytest.mark.asyncio(loop_scope="session")  # only the DB/API tests share the session loop


# ---------------------------------------------------------------- fakes
class FakeEmbedder(BaseModel):
    """Embeds the mean colour of the crop (so similar garments are similar), padded to spec.dims."""

    calls = 0

    def embed_image(self, images):
        FakeEmbedder.calls += 1
        out = []
        for im in images:
            v = np.zeros(self.spec.dims, np.float32)
            v[:3] = np.asarray(im.convert("RGB"), np.float32).reshape(-1, 3).mean(0) / 255 + 0.05
            out.append(v / np.linalg.norm(v))
        return np.stack(out)


class FakeDino(BaseModel):
    def extract_features(self, images):
        feats = []
        for im in images:
            a = np.asarray(im.convert("RGB").resize((8, 8)), np.float32).reshape(-1, 3) / 255 + 0.05
            p = np.zeros((64, self.spec.dims), np.float32)
            p[:, :3] = a
            p /= np.linalg.norm(p, axis=1, keepdims=True)
            g = p.mean(0)
            feats.append(Features(global_=g / np.linalg.norm(g), patches=p, grid=(8, 8)))
        return feats


def fake_registry(*, enabled=("vision_openclip_enabled",), fail=(), revision="fake-rev-1", loads=None):
    flags = SimpleNamespace(vision_device="cpu", **{f: True for f in enabled})
    reg = Registry(settings_getter=lambda: flags)

    def loader_for(spec):
        def load(spec, device):
            if loads is not None:
                loads.append(spec.key)
            if spec.key in fail:
                raise RuntimeError("weights corrupt")
            cls = FakeDino if "extract_features" in spec.capabilities else FakeEmbedder
            return cls(spec, device=device, resolved_revision=revision)

        return load

    for spec in catalog.SPECS:
        reg.register(spec, loader_for(spec))
    return reg


def _solid(colour, size=(256, 320)):
    return Image.new("RGB", size, colour)


def _garment_scene(garment=(40, 70, 160), scene=(200, 170, 120), size=(320, 480)):
    """A plain warm scene with a rectangular garment region and a skin-toned 'face' above it."""
    arr = np.zeros((size[1], size[0], 3), np.uint8)
    arr[:] = scene
    yy = np.mgrid[0 : size[1], 0 : size[0]][0]
    arr[:] = np.clip(arr + ((yy / size[1]) * 30)[..., None], 0, 255)  # gradient so curves have work to do
    mask = np.zeros((size[1], size[0]), bool)
    mask[160:400, 80:240] = True
    arr[mask] = garment
    arr[60:140, 120:200] = (224, 172, 140)  # skin
    return Image.fromarray(arr), mask


# ---------------------------------------------------------------- registry
def test_disabled_model_never_loads():
    loads = []
    reg = fake_registry(enabled=(), loads=loads)
    with pytest.raises(ModelDisabled):
        reg.get("dinov2-small")
    assert reg.try_get("dinov2-small") is None and loads == []


def test_model_is_loaded_once_and_shared_across_threads():
    loads = []
    reg = fake_registry(enabled=("vision_dinov2_enabled",), loads=loads)
    got = []
    threads = [threading.Thread(target=lambda: got.append(reg.get("dinov2-small"))) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert loads == ["dinov2-small"] and len({id(m) for m in got}) == 1
    status = {s["key"]: s for s in reg.status()}
    assert status["dinov2-small"]["loaded"] and "load_ms" in status["dinov2-small"]
    assert status["dinov2-small"]["metadata"]["revision"] == "fake-rev-1"


def test_model_failure_degrades_to_none_and_is_reported():
    reg = fake_registry(enabled=("vision_openclip_enabled",), fail=("openclip-b32",))
    assert reg.try_get("openclip-b32") is None
    assert next(s for s in reg.status() if s["key"] == "openclip-b32")["failed"].startswith("RuntimeError")
    with pytest.raises(UnknownModel):
        reg.get("nope")


def test_unimplemented_capability_and_adapter_are_explicit():
    reg = Registry(settings_getter=lambda: SimpleNamespace(vision_sam_enabled=True, vision_device="cpu"))
    reg.register(next(s for s in catalog.SPECS if s.key == "sam2-tiny"))
    with pytest.raises(CapabilityMissing):
        reg.get("sam2-tiny")  # Phase 2C adapter does not exist yet: loud, not silent
    model = fake_registry().get("openclip-b32")
    with pytest.raises(CapabilityMissing):
        model.segment(_solid((0, 0, 0)), {})


def test_catalog_flags_exist_default_off_and_keys_are_unique():
    defaults = Settings()
    keys = [s.key for s in catalog.SPECS]
    assert len(keys) == len(set(keys))
    for spec in catalog.SPECS:
        assert getattr(defaults, spec.flag) is False, spec.flag
    for flag in ("fidelity_v2_enabled", "retrieval_experiment_enabled", "aesthetic_finishing_enabled"):
        assert getattr(defaults, flag) is False
    assert len({s.family for s in catalog.SPECS if s.family == "fashion"}) == 1  # exactly one fashion model


def test_embedding_dimensions_match_spec():
    reg = fake_registry(enabled=("vision_openclip_enabled", "vision_siglip_enabled", "vision_fashion_enabled"))
    for key in ("openclip-b32", "siglip2-b16", "fashion-siglip"):
        emb = reg.get(key).embed_image([_solid((10, 20, 30)), _solid((200, 10, 10))])
        assert emb.shape == (2, reg.spec(key).dims)
        assert np.allclose(np.linalg.norm(emb, axis=1), 1, atol=1e-5)


# ---------------------------------------------------------------- artifact identity
def _meta(**overrides):
    spec = next(s for s in catalog.SPECS if s.key == "dinov2-small")
    meta = model_metadata(spec, device="cpu", resolved_revision="abc123def456")
    return {**meta, **overrides}


def test_artifact_version_is_deterministic_and_sensitive_to_everything_that_changes_numbers():
    base = artifact_version(_meta(), "patches")
    assert base == artifact_version(_meta(device="cuda"), "patches")  # device does not change identity
    assert len(base) <= 60 and base.startswith("dinov2-small:patches:")
    for change in ({"revision": "fffffff00000"}, {"preprocessing_version": "hf-dinov2-518-v1"},
                   {"model_id": "facebook/dinov2-base"}, {"dims": 768}, {"precision": "fp16"}):
        assert artifact_version(_meta(**change), "patches") != base, change
    assert artifact_version(_meta(), "global") != base


@pytest.mark.parametrize("revision", [None, "main", "unknown"])
def test_unpinned_models_cannot_produce_cacheable_artifacts(revision):
    with pytest.raises(UnpinnedModel):
        artifact_version(_meta(revision=revision), "global")


def test_every_catalog_key_fits_the_artifact_column():
    for spec in catalog.SPECS:
        meta = model_metadata(spec, device="cpu", resolved_revision="0" * 40)
        assert len(artifact_version(meta, "patches")) <= 60


def test_registry_rejects_long_keys_and_unknown_capabilities():
    with pytest.raises(ValueError):
        ModelSpec(key="x" * 25, family="f", model_id="m", revision="r", preprocessing_version="p", dims=1,
                  flag="f", capabilities=frozenset({"embed_image"}))
    with pytest.raises(ValueError):
        ModelSpec(key="x", family="f", model_id="m", revision="r", preprocessing_version="p", dims=1, flag="f",
                  capabilities=frozenset({"telepathy"}))


def test_vector_encoding_roundtrip_and_tamper_detection():
    arr = np.random.default_rng(0).standard_normal((16, 384)).astype(np.float32)
    data, sha = artifacts.encode_vector(arr)
    assert np.array_equal(artifacts.decode_vector(data, sha), arr)
    with pytest.raises(ValueError):
        artifacts.decode_vector(data[:-1] + b"\x00", sha)


# ---------------------------------------------------------------- metrics
def test_rank_metrics_on_known_values():
    assert fm.spearman([1, 2, 3, 4], [10, 20, 30, 40]) == pytest.approx(1)
    assert fm.spearman([1, 2, 3, 4], [4, 3, 2, 1]) == pytest.approx(-1)
    assert fm.kendall_tau_b([1, 2, 3, 4, 5], [1, 2, 3, 5, 4]) == pytest.approx(0.8)
    assert fm.kendall_tau_b([1, 1, 2, 2], [1, 2, 3, 4]) == pytest.approx(4 / np.sqrt(4 * 6))
    assert list(fm.rankdata([3, 1, 3, 2])) == [3.5, 1, 3.5, 2]


def test_detection_metrics_on_known_values():
    assert fm.auroc([0.1, 0.4, 0.35, 0.8], [False, False, True, True]) == pytest.approx(0.75)
    assert fm.auroc([1, 1, 1, 1], [True, False, True, False]) == pytest.approx(0.5)  # ties count half
    assert fm.auprc([0.1, 0.4, 0.35, 0.8], [False, False, True, True]) == pytest.approx((1 + 2 / 3) / 2)
    d = fm.detection([0.9, 0.8, 0.2, 0.1], [True, True, False, False])  # low score = unacceptable
    assert d["auroc_unacceptable"] == 1 and d["auprc_unacceptable"] == 1
    assert fm.auroc([0.5], [True]) is None


def test_operating_point_and_threshold_selection():
    scores = [0.9, 0.85, 0.7, 0.6, 0.3]
    sev = ["none", "none", "major", "minor", "critical"]
    good = [True, True, False, False, False]
    t = fm.threshold_for_max_severe_fa(scores, sev, max_rate=0.0)
    op = fm.operating_point(scores, good, sev, t)
    assert op["severe_false_accepts"] == 0 and op["false_rejects"] == 0 and t == pytest.approx(0.85)


def test_calibration_and_logistic_combination():
    rng = np.random.default_rng(1)
    x = rng.uniform(0, 1, (400, 2))
    y = (x[:, 0] + 0.1 * rng.standard_normal(400) > 0.5).astype(float)  # only feature 0 matters
    model = fm.fit_logistic(x, y)
    assert model["weights"][0] > 5 * abs(model["weights"][1])
    p = fm.predict_logistic(model, x)
    assert fm.expected_calibration_error(p, y.astype(bool)) < 0.08
    assert fm.expected_calibration_error([1.5], [True]) is None  # raw scores outside [0,1] are not probabilities


def test_paired_cluster_bootstrap_distinguishes_real_and_null_improvements():
    rng = np.random.default_rng(2)
    garments = np.repeat([f"g{i}" for i in range(60)], 4)
    acceptable = np.repeat(rng.random(60) > 0.4, 4)
    good_signal = acceptable + 0.3 * rng.standard_normal(240)
    noise = rng.standard_normal(240)
    better = fm.paired_auroc_delta(noise, good_signal, acceptable, garments, n=300)
    assert better["delta_auroc"] > 0.3 and better["credible"]
    same = fm.paired_auroc_delta(good_signal, good_signal + 1e-9 * rng.standard_normal(240), acceptable, garments,
                                 n=300)
    assert not same["credible"]
    assert fm.cluster_bootstrap(lambda idx: 0.5, ["a", "b"]) is None  # too few garments for an interval


def test_rater_agreement_is_the_human_ceiling():
    ratings = [[("a", v), ("b", v), ("c", 6 - v)] for v in [1, 2, 3, 4, 5] * 4]
    assert fm.rater_agreement(ratings) == pytest.approx((1 - 1 - 1) / 3)


# ---------------------------------------------------------------- signals
def test_patch_correspondence_is_alignment_free():
    rng = np.random.default_rng(3)
    src = rng.standard_normal((64, 32)).astype(np.float32)
    src /= np.linalg.norm(src, axis=1, keepdims=True)
    valid = np.ones(64, bool)
    shuffled = src[rng.permutation(64)]  # same details, different places (pose change)
    same = signals.patch_correspondence(src, valid, shuffled, valid)
    assert same["local"] == pytest.approx(1, abs=1e-5) and same["mnn_ratio"] == 1
    missing = shuffled.copy()
    missing[:16] = shuffled[16:32]  # 16 source details replaced by duplicates of others
    lost = signals.patch_correspondence(src, valid, missing, valid)
    assert lost["src_to_gen"] < 0.95 and lost["gen_to_src"] == pytest.approx(1, abs=1e-5)
    assert signals.patch_correspondence(src, ~valid, src, valid)["local"] is None


def test_patch_validity_follows_the_garment_mask():
    m = np.zeros((80, 80), bool)
    m[:, :40] = True
    v = signals.patch_validity(m, (4, 4)).reshape(4, 4)
    assert v[:, :2].all() and not v[:, 2:].any()


def test_texture_signal_separates_textured_from_flat():
    rng = np.random.default_rng(4)
    knit = Image.fromarray((rng.random((256, 256, 3)) * 255).astype(np.uint8))
    flat = _solid((128, 128, 128), (256, 256))
    mask = np.ones((256, 256), bool)
    view = lambda im: signals.GarmentView(im, mask, "test", im, mask)  # noqa: E731
    same = signals.texture_similarity(view(knit), view(knit))["texture_lbp"]
    diff = signals.texture_similarity(view(knit), view(flat))["texture_lbp"]
    assert same == pytest.approx(1) and diff < 0.5


def test_garment_crop_neutralises_the_scene():
    img, mask = _garment_scene()
    crop, cm = signals.garment_crop(img, mask)
    arr = np.asarray(crop)
    assert crop.size[0] < img.size[0] and (arr[~cm] == signals.NEUTRAL).all()


def test_signal_failure_is_isolated():
    reg = fake_registry(enabled=("vision_openclip_enabled", "vision_dinov2_enabled"), fail=("dinov2-small",))
    img, mask = _garment_scene()
    view = signals.GarmentView(img, mask, "test", *signals.garment_crop(img, mask))
    comps, latency, errors = signals.run_signals(["openclip", "dinov2", "texture"], view, view,
                                                 {"registry": reg})
    assert comps["openclip"] == pytest.approx(1, abs=1e-5) and "dinov2" in errors
    assert "texture_lbp" in comps and set(latency) == {"openclip", "dinov2", "texture"}


# ---------------------------------------------------------------- benchmark schema (showpic-fidelity-benchmark-v1)
def _img(path, colour):
    im = Image.new("RGB", (256, 320), colour)
    im.putpixel((0, 0), tuple(hashlib.sha256(path.name.encode()).digest()[:3]))  # unique bytes per file
    im.save(path)
    return {"path": path.name, "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}


def _rated_pair(tmp_path, pair_id, garment_id, split, acceptable=True, colour=(40, 70, 160), out=None, **kw):
    rating = {"rater_id": "r1", "blinded": True, "overall_identity": 5 if acceptable else 2, "realism": 4,
              "keep_intent": acceptable, "redo_intent": not acceptable, "colour": 5 if acceptable else 2}
    row = {
        "benchmark_version": "showpic-fidelity-benchmark-v1", "pair_id": pair_id, "garment_id": garment_id,
        "split": split, "source": _img(tmp_path / f"{garment_id}-src.png", colour),
        "generated": _img(tmp_path / f"{pair_id}-gen.png", out or colour), "category": "jacket",
        "preset_kind": "studio", "sampling_group": "representative",
        "consent": {"status": "approved", "scope": "garment_fidelity_benchmark", "record_id": "c1"},
        "adjudication": {"status": "final", "reviewer_ids": ["r1"]}, "acceptable": acceptable,
        "severity": "none" if acceptable else "major",
        "labels": {k: "pass" for k in ("colour", "category", "logo", "print", "text", "components", "texture",
                                       "silhouette")},
        "failure_types": [] if acceptable else ["COLOUR_CHANGED"], "ratings": [rating], "material": "denim",
    }
    row["lineage"] = {"workspace_ref": "ws000000", "garment_ref": f"{garment_id:0>8}", "shoot_ref": "shoot000",
                      "output_ref": f"out-{pair_id:0>8}", "attempt_ref": f"att-{pair_id:0>8}", "attempt_number": 1,
                      "source_sha256": row["source"]["sha256"], "provider": "mock", "provider_model": "mock-1",
                      "selected": True, "outcome": "kept"}
    row.update(kw)
    return row


def _write(tmp_path, rows):
    path = tmp_path / "pairs.jsonl"
    path.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")
    return path


def test_rated_benchmark_version_validates(tmp_path):
    pairs = load_pairs(_write(tmp_path, [_rated_pair(tmp_path, "p1", "g1", "validation")]))
    assert pairs[0].ratings[0].overall_identity == 5


@pytest.mark.parametrize("change, message", [
    ({"ratings": None}, "at least one rating"),
    ({"ratings": [{"rater_id": "r", "blinded": False, "overall_identity": 3, "realism": 3, "keep_intent": True,
                   "redo_intent": False}]}, "blinded"),
    ({"ratings": [{"rater_id": "r", "blinded": True, "overall_identity": 3, "realism": 3, "keep_intent": True,
                   "redo_intent": True}]}, "both keep and redo"),
    ({"ratings": [{"rater_id": "r", "blinded": True, "overall_identity": 6, "realism": 3, "keep_intent": True,
                   "redo_intent": False}]}, "less than or equal to 5"),
    ({"benchmark_version": "garment-fidelity-benchmark-v1"}, "ratings require"),
])
def test_rated_benchmark_rejects_bad_rows(tmp_path, change, message):
    row = _rated_pair(tmp_path, "p1", "g1", "validation")
    row.update(change)
    with pytest.raises(ValueError, match=message):
        load_pairs(_write(tmp_path, [row]))


def test_duplicate_rater_and_mixed_versions_are_rejected(tmp_path):
    row = _rated_pair(tmp_path, "p1", "g1", "validation")
    row["ratings"] = row["ratings"] * 2
    with pytest.raises(ValueError, match="Duplicate rater"):
        load_pairs(_write(tmp_path, [row]))
    old = _rated_pair(tmp_path, "p2", "g2", "validation", benchmark_version="garment-fidelity-benchmark-v1")
    old.pop("ratings")
    with pytest.raises(ValueError, match="mixes benchmark versions"):
        load_pairs(_write(tmp_path, [_rated_pair(tmp_path, "p1", "g1", "validation"), old]))


def test_split_leakage_is_rejected_for_rated_pairs(tmp_path):
    rows = [_rated_pair(tmp_path, "p1", "g1", "development"), _rated_pair(tmp_path, "p2", "g1", "validation")]
    with pytest.raises(ValueError, match="spans splits"):
        load_pairs(_write(tmp_path, rows))


def test_signal_evaluation_end_to_end_with_fake_models(tmp_path, monkeypatch):
    from scripts import evaluate_fidelity as ev
    from app.ai import imaging

    monkeypatch.setattr(imaging, "output_Apparel_mask",
                        lambda image, category: (np.ones((image.height, image.width), bool), "test_mask"))
    reg = fake_registry(enabled=("vision_openclip_enabled", "vision_dinov2_enabled", "vision_siglip_enabled"))
    import app.vision

    monkeypatch.setattr(app.vision, "registry", reg)
    rows = []
    for i in range(12):
        for split in ("development", "validation"):
            good = i % 3 != 0
            colour = (30 + 15 * i, 60, 150)
            rows.append(_rated_pair(tmp_path, f"{split}-{i}", f"{split}-g{i}", split, acceptable=good, colour=colour,
                                    out=colour if good else (200, 60, 30)))
    report = ev.evaluate_signals(_write(tmp_path, rows),
                                 ["current_qa", "openclip", "dinov2", "siglip2"], "validation")
    assert report["pairs"] == 12 and report["fit_pairs"] == 12
    assert report["components"]["openclip"]["auroc_unacceptable"] == 1.0  # fake embedder sees the colour swap
    assert "vs_baseline" in report["components"]["openclip"] and "operating_point" in report["components"]["qa_score"]
    assert set(report["latency"]) >= {"segmentation_prep", "current_qa", "openclip", "dinov2", "siglip2"}
    assert set(report["memory_mb"]) == {"current_qa", "openclip", "dinov2", "siglip2"}
    assert "qa+dinov2+openclip" in report["combinations"]
    assert all(set(row["decisions"]) >= {"qa_score", "openclip", "siglip2", "dinov2_global"}
               for row in report["predictions"])
    assert report["decisions"]["qa_score"]["scored_pairs"] == 12
    assert report["decisions"]["qa_score"]["correct"] + report["decisions"]["qa_score"]["incorrect"] == 12
    assert all(row["memory_mb"]["siglip2"]["peak_rss_delta_mb"] >= 0 for row in report["predictions"])
    assert report["models"][0]["key"] == "openclip-b32" and report["models"][0]["loaded"]
    with pytest.raises(ValueError, match="must differ"):
        ev.evaluate_signals(_write(tmp_path, rows), ["texture"], "development")


def test_benchmark_records_unavailable_signal_without_inventing_a_decision():
    from scripts.evaluate_fidelity import benchmark_decisions

    fit = [{"components": {"qa_score": 0.9}, "severity": "none"}]
    rows = [{"components": {"qa_score": 0.9}, "acceptable": True}]
    result = benchmark_decisions(rows, fit, ["qa_score", "siglip2"])
    assert rows[0]["decisions"]["siglip2"]["decision"] is None
    assert rows[0]["decisions"]["siglip2"]["correct"] is None
    assert result["siglip2"]["scored_pairs"] == 0


# ---------------------------------------------------------------- EXCLUSIVE V1
def test_exclusive_is_deterministic_and_never_mutates_the_input():
    img, mask = _garment_scene()
    before = img.tobytes()
    a, ra = exclusive.finish(img, mask, input_sha256="a" * 64)
    b, rb = exclusive.finish(img, mask, input_sha256="a" * 64)
    assert a.tobytes() == b.tobytes() and img.tobytes() == before
    assert ra["params_hash"] == rb["params_hash"] and ra["preset_version"] == "exclusive-v1"
    c, _ = exclusive.finish(img, mask, input_sha256="b" * 64)  # grain seed follows the input identity
    assert c.tobytes() != a.tobytes()
    assert a.tobytes() != before  # it actually did something


@pytest.mark.parametrize("name, garment", [("cream", (236, 226, 200)), ("blue", (40, 70, 160)),
                                           ("red", (180, 30, 35)), ("black", (22, 22, 24))])
def test_exclusive_keeps_garment_colour_within_limit(name, garment):
    img, mask = _garment_scene(garment=garment)
    _, report = exclusive.finish(img, mask, input_sha256=hashlib.sha256(name.encode()).hexdigest())
    assert report["garment_protected"] and report["within_limit"], report["garment_shift"]
    assert report["garment_shift"]["max_hue_shift_deg"] < 6


def test_colour_guard_pulls_an_aggressive_grade_back():
    img, mask = _garment_scene(garment=(236, 226, 200))  # cream: the classic cream -> yellow failure
    harsh = exclusive.with_params(exposure_strength=1.0, exposure_max=1.6, garment_tone_strength=1.0, contrast=0.6,
                                  black_fade=0.1)
    _, report = exclusive.finish(img, mask, input_sha256="c" * 64, params=harsh, max_garment_delta_e=2.0)
    assert report["garment_shift_before_guard"] > 2.0
    assert report["garment_grade_strength"] < 1 and report["within_limit"]


def test_unmasked_grade_would_move_the_garment_more_than_the_protected_grade():
    img, mask = _garment_scene(garment=(40, 70, 160))
    loud = exclusive.with_params(saturation=0.6, split_tone=0.08, wb_strength=1.0, wb_max_gain=0.15)
    _, unprotected = exclusive.finish(img, mask, input_sha256="d" * 64, params=loud, protect=False,
                                      max_garment_delta_e=99)
    _, protected = exclusive.finish(img, mask, input_sha256="d" * 64, params=loud, max_garment_delta_e=99)
    assert unprotected["mode"] == "unprotected" and protected["mode"] == "garment_aware"
    assert protected["garment_shift"]["max_weighted_delta_e"] < unprotected["garment_shift"]["max_weighted_delta_e"]
    assert protected["garment_shift"]["max_hue_shift_deg"] < unprotected["garment_shift"]["max_hue_shift_deg"]


def test_without_a_mask_the_grade_falls_back_to_the_safe_global_mode():
    img, _ = _garment_scene(garment=(236, 226, 200))
    _, report = exclusive.finish(img, None, input_sha256="e" * 64)
    assert report["mode"] == "safe_global" and not report["garment_protected"] and report["within_limit"]


def test_instagram_crop_is_4x5_and_keeps_the_garment():
    img, mask = _garment_scene(size=(320, 480))
    ig = exclusive.instagram_portrait(img, mask)
    assert ig.size == (1080, 1350)
    assert exclusive.encode_jpeg(ig)[:2] == b"\xff\xd8"


# ---------------------------------------------------------------- integration: artifacts, outbox, tasks
def test_ml_artifacts_are_workspace_isolated_and_identity_exact():
    from app.db.models import Workspace

    with sync_session() as db:
        ws = [Workspace(name=f"iso-{i}-{uuid.uuid4().hex[:6]}") for i in range(2)]
        db.add_all(ws)
        db.flush()
        ws_a, ws_b = ws[0].id, ws[1].id
    entity = uuid.uuid4()
    ident = artifacts.ml_identity(_meta(), "global", mask_version="cloth-seg-v1")
    vec = np.arange(384, dtype=np.float32)
    row = artifacts.put_vector(workspace_id=ws_a, entity_type="generation_attempt", entity_id=entity, kind="global",
                               input_hash="f" * 64, identity=ident, array=vec, model_meta=_meta())
    found = artifacts.find_entity(workspace_id=ws_a, entity_type="generation_attempt", entity_id=entity,
                                  kind="global", input_hash="f" * 64, **ident)
    assert found is not None and np.array_equal(artifacts.load_vector(found), vec)
    assert found.object_key.startswith(f"ws/{ws_a}/ml/generation_attempt/{entity}/global/")
    assert row.payload["shape"] == [384]
    assert artifacts.find_entity(workspace_id=ws_b, entity_type="generation_attempt", entity_id=entity,
                                 kind="global", input_hash="f" * 64, **ident) is None
    other_prep = {**ident, "preprocessing_version": "hf-dinov2-518-v1"}
    assert artifacts.find_entity(workspace_id=ws_a, entity_type="generation_attempt", entity_id=entity,
                                 kind="global", input_hash="f" * 64, **other_prep) is None
    other_mask = {**ident, "mask_version": "sam2-v1"}
    assert artifacts.find_entity(workspace_id=ws_a, entity_type="generation_attempt", entity_id=entity,
                                 kind="global", input_hash="f" * 64, **other_mask) is None
    with pytest.raises(ValueError):
        artifacts.find_entity(workspace_id=None, entity_type="garment", entity_id=entity, kind="x",
                              input_hash="f" * 64, algorithm_version="v")
    with pytest.raises(ValueError):
        artifacts.put_entity(workspace_id=ws_a, entity_type="shoot", entity_id=entity, kind="x",
                             input_hash="f" * 64, algorithm_version="v", payload={})


async def _done_output(client, monkeypatch, **flags):
    for name, value in flags.items():
        monkeypatch.setattr(settings, name, value)
    h = await signup(client, f"p2-{uuid.uuid4().hex[:6]}@example.com")
    g = await ready_Apparel(client, h)
    shoot = await new_shoot(client, h, g, n=1)
    oid = uuid.UUID(shoot["outputs"][0]["id"])
    with sync_session() as db:
        out = db.get(Output, oid)
        attempt = db.scalar(select(GenerationAttempt).where(GenerationAttempt.output_id == oid,
                                                            GenerationAttempt.selected.is_(True)))
        return out, attempt


def _visual_rows(oid):
    with sync_session() as db:
        return list(db.scalars(select(JobOutbox).where(JobOutbox.logical_key.like(f"visual.%:{oid}:%"))))


@aio
async def test_production_path_is_unchanged_with_all_phase2_flags_off(client, monkeypatch):
    out, attempt = await _done_output(client, monkeypatch)
    assert out.status in ("ready", "needs_review") and out.image_key == attempt.candidate_key
    assert _visual_rows(out.id) == []
    assert visual.finish_output(out.id, attempt.id) == "disabled"
    assert visual.fidelity_shadow(out.id, attempt.id) == "disabled"


@aio
async def test_finishing_writes_a_versioned_derived_artifact_and_preserves_the_raw_candidate(client, monkeypatch):
    out, attempt = await _done_output(client, monkeypatch, aesthetic_finishing_enabled=True)
    rows = _visual_rows(out.id)
    assert [r.job_type for r in rows] == ["visual.finish_output"] and rows[0].queue == "postprocess-exports"
    raw_before = storage.get_bytes(attempt.candidate_key)
    assert visual.finish_output(out.id, attempt.id) == "finished"
    assert visual.finish_output(out.id, attempt.id) == "cached"  # reproducible identity, computed once
    with sync_session() as db:
        art = db.scalar(select(VersionedArtifact).where(VersionedArtifact.entity_id == attempt.id,
                                                        VersionedArtifact.kind == visual.FINISH_KIND))
        after = db.get(Output, out.id)
    assert art.algorithm_version.startswith("exclusive-v1:") and art.preprocessing_version == "aesthetic-engine-v1"
    assert art.input_hash == hashlib.sha256(raw_before).hexdigest() and art.object_key != attempt.candidate_key
    assert art.payload["source_key"] == attempt.candidate_key and art.payload["params"]
    assert (after.image_key, after.status, after.qa_score) == (out.image_key, out.status, out.qa_score)
    assert storage.get_bytes(attempt.candidate_key) == raw_before
    assert Image.open(__import__("io").BytesIO(storage.get_bytes(art.payload["instagram_key"]))).size == (1080, 1350)


@aio
async def test_finishing_failure_leaves_the_output_intact(client, monkeypatch):
    from app.workers import tasks

    out, attempt = await _done_output(client, monkeypatch, aesthetic_finishing_enabled=True)

    def boom(*a, **k):
        raise RuntimeError("grade exploded")

    monkeypatch.setattr(exclusive, "finish", boom)
    assert tasks.finish_output_task.run(str(out.id), str(attempt.id)) == "failed"
    with sync_session() as db:
        after = db.get(Output, out.id)
    assert (after.image_key, after.status) == (out.image_key, out.status)


@aio
async def test_shadow_fidelity_stores_components_and_vectors_on_the_attempt(client, monkeypatch):
    out, attempt = await _done_output(client, monkeypatch, fidelity_v2_enabled=True)
    assert [r.job_type for r in _visual_rows(out.id)] == ["visual.fidelity_shadow"]
    reg = fake_registry(enabled=("vision_openclip_enabled", "vision_dinov2_enabled"))
    assert visual.fidelity_shadow(out.id, attempt.id, registry=reg) == "scored"
    with sync_session() as db:
        arts = list(db.scalars(select(VersionedArtifact).where(VersionedArtifact.workspace_id == out.workspace_id)))
        after = db.get(Output, out.id)
    scores = next(a for a in arts if a.kind == visual.FIDELITY_KIND)
    assert scores.entity_type == "generation_attempt" and scores.entity_id == attempt.id
    assert scores.payload["mode"] == "shadow" and {"openclip", "dinov2_global", "dinov2_local",
                                                    "texture_lbp"} <= set(scores.payload["components"])
    by_entity = {(a.entity_type, a.kind) for a in arts if a.object_key and a.object_key.endswith(".npy")}
    assert {("garment", "embedding"), ("generation_attempt", "embedding"), ("garment", "patches"),
            ("generation_attempt", "patches"), ("generation_attempt", "global")} <= by_entity
    assert after.status == out.status and after.qa_score == out.qa_score  # shadow never gates

    # second attempt-level run reuses the cached source embedding (no new source embed call)
    FakeEmbedder.calls = 0
    with sync_session() as db:
        db.query(VersionedArtifact).filter(VersionedArtifact.id == scores.id).delete()
    visual.fidelity_shadow(out.id, attempt.id, registry=reg)
    assert FakeEmbedder.calls == 1  # generated crop only


@aio
async def test_shadow_fidelity_degrades_when_a_model_fails(client, monkeypatch):
    out, attempt = await _done_output(client, monkeypatch, fidelity_v2_enabled=True)
    reg = fake_registry(enabled=("vision_openclip_enabled", "vision_dinov2_enabled"), fail=("dinov2-small",))
    assert visual.fidelity_shadow(out.id, attempt.id, registry=reg) == "partial"
    with sync_session() as db:
        scores = db.scalar(select(VersionedArtifact).where(VersionedArtifact.entity_id == attempt.id,
                                                           VersionedArtifact.kind == visual.FIDELITY_KIND))
    assert "openclip" in scores.payload["components"] and "dinov2" in scores.payload["errors"]


@aio
async def test_unpinned_models_score_but_never_persist_vectors(client, monkeypatch):
    out, attempt = await _done_output(client, monkeypatch, fidelity_v2_enabled=True)
    reg = fake_registry(enabled=("vision_openclip_enabled",), revision="main")
    assert visual.fidelity_shadow(out.id, attempt.id, registry=reg) == "scored"
    with sync_session() as db:
        npy = db.scalars(select(VersionedArtifact).where(VersionedArtifact.workspace_id == out.workspace_id,
                                                         VersionedArtifact.object_key.like("%.npy"))).all()
    assert npy == []
