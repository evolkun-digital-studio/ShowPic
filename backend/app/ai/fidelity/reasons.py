"""Explain fidelity decisions using only measured, calibrated signals.

An absent threshold means that signal is experimental and cannot assert a failure.
The legacy colour score reaches zero at its existing, scene-dependent delta-E limit.
"""

from __future__ import annotations


def failure_reasons(
    report: dict,
    *,
    pass_threshold: float,
    identity_score: float | None = None,
    identity_threshold: float | None = None,
    semantic_score: float | None = None,
    semantic_threshold: float | None = None,
    combined_score: float | None = None,
    combined_threshold: float | None = None,
) -> list[str]:
    reasons = []
    colour = (report.get("components") or {}).get("colour")
    if colour is not None and colour <= 0:
        reasons.append("COLOR_MISMATCH")
    if identity_score is not None and identity_threshold is not None and identity_score < identity_threshold:
        reasons.append("GARMENT_IDENTITY_LOW")
    if semantic_score is not None and semantic_threshold is not None and semantic_score < semantic_threshold:
        reasons.append("SEMANTIC_SIMILARITY_LOW")
    score = combined_score if combined_score is not None else report.get("score")
    threshold = combined_threshold if combined_score is not None else pass_threshold
    if score is not None and threshold is not None and score < threshold:
        reasons.append("FIDELITY_SCORE_LOW")
    return reasons
