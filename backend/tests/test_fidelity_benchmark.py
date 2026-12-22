"""Benchmark labels, consent, integrity, splits, and current-QA evaluation."""

import hashlib
import json

import numpy as np
import pytest
from PIL import Image

from app.ai.fidelity.benchmark import assigned_split, load_pairs, write_splits
from scripts.evaluate_fidelity import evaluate, metrics, report_markdown


def _image(path, colour):
    Image.new("RGB", (512, 512), colour).save(path)
    return {"path": path.name, "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}


def _pair(tmp_path, pair_id="one", garment_id="garment-one", split=None):
    source = _image(tmp_path / f"{pair_id}-source.png", (60, 40, 20))
    generated = _image(tmp_path / f"{pair_id}-output.png", (70 + sum(map(ord, pair_id)) % 30, 45, 25))
    return {
        "benchmark_version": "garment-fidelity-benchmark-v1", "pair_id": pair_id,
        "garment_id": garment_id, "split": split,
        "source": source, "generated": generated, "category": "jacket", "preset_kind": "studio",
        "sampling_group": "representative",
        "consent": {"status": "approved", "scope": "garment_fidelity_benchmark", "record_id": "permission-1"},
        "adjudication": {"status": "final", "reviewer_ids": ["reviewer-a", "reviewer-b"]},
        "acceptable": True, "severity": "none",
        "labels": {key: "pass" for key in
                   ("colour", "category", "logo", "print", "text", "components", "texture", "silhouette")},
        "failure_types": [],
    }


def _manifest(tmp_path, rows):
    path = tmp_path / "pairs.jsonl"
    path.write_text("\n".join(json.dumps(row) for row in rows) + "\n", encoding="utf-8")
    return path


def test_consent_and_final_label_required(tmp_path):
    row = _pair(tmp_path)
    row["consent"]["status"] = "pending"
    with pytest.raises(ValueError, match="consent"):
        load_pairs(_manifest(tmp_path, [row]))
    row["consent"]["status"] = "approved"
    row["adjudication"]["status"] = "draft"
    with pytest.raises(ValueError, match="final"):
        load_pairs(_manifest(tmp_path, [row]))


def test_image_integrity_and_path_boundary(tmp_path):
    row = _pair(tmp_path)
    row["generated"]["sha256"] = "0" * 64
    with pytest.raises(ValueError, match="hash mismatch"):
        load_pairs(_manifest(tmp_path, [row]))
    row["generated"]["path"] = "../elsewhere.png"
    with pytest.raises(ValueError, match="out-of-directory"):
        load_pairs(_manifest(tmp_path, [row]))


def test_identity_and_source_leakage(tmp_path):
    first = _pair(tmp_path, "a", "same", "development")
    second = _pair(tmp_path, "b", "same", "test")
    with pytest.raises(ValueError, match="identity spans splits"):
        load_pairs(_manifest(tmp_path, [first, second]))
    second["garment_id"] = "different"
    second["source"] = first["source"]
    with pytest.raises(ValueError, match="multiple garment identities"):
        load_pairs(_manifest(tmp_path, [first, second]))


def test_split_is_stable_and_refuses_overwrite(tmp_path):
    rows = [_pair(tmp_path, "a", "same"), _pair(tmp_path, "b", "same")]
    manifest = _manifest(tmp_path, rows)
    output = tmp_path / "split.jsonl"
    write_splits(load_pairs(manifest), output, "showpic-v1")
    split_rows = load_pairs(output, require_splits=True)
    assert split_rows[0].split == split_rows[1].split == assigned_split("same", "showpic-v1")
    with pytest.raises(FileExistsError):
        write_splits(load_pairs(manifest), output, "showpic-v1")


def test_metrics_separates_false_accepts_and_review_burden():
    result = metrics([
        {"acceptable": False, "decision": "PASS", "score": 0.9, "latency_ms": 10, "mask_source": "cloth_seg"},
        {"acceptable": False, "decision": "REVIEW", "score": 0.5, "latency_ms": 20, "mask_source": "fallback"},
        {"acceptable": True, "decision": "REVIEW", "score": 0.7, "latency_ms": 30, "mask_source": "cloth_seg"},
        {"acceptable": True, "decision": "PASS", "score": 0.9, "latency_ms": 40, "mask_source": "cloth_seg"},
    ])
    assert result["false_accept_rate"] == 0.5
    assert result["correct_review_rate"] == 0.5
    assert result["mask_methods"] == {"cloth_seg": 3, "fallback": 1}


def test_evaluator_uses_current_qa_and_reports_version(tmp_path, monkeypatch):
    from app.ai import imaging

    row = _pair(tmp_path, split="validation")
    manifest = _manifest(tmp_path, [row])
    monkeypatch.setattr(imaging, "output_Apparel_mask",
                        lambda image, category: (np.ones((256, 256), dtype=bool), "test-mask"))
    report = evaluate(manifest, "validation")
    assert report["qa_version"] == "colour-palette-v1"
    assert report["metrics"]["pairs"] == 1
    assert report["predictions"][0]["mask_source"] == "test-mask"
    assert report["versions"]["code_sha256"]["qa"]
    assert "Current QA has PASS and REVIEW only" in report_markdown(report)
