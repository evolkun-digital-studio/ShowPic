"""Small numpy preference ranker with a garment-held-out comparison against the existing QA ranking."""

import hashlib
import math

import numpy as np

from app.core.config import settings

FEATURE_VERSION = "qa-preference-v1"
FEATURE_NAMES = ("bias", "qa_score", "colour", "palette", "style", "has_colour", "has_palette", "has_style")


def features(output) -> list[float]:
    details = output.qa_details or {}
    components = details.get("components") or {}
    style = details.get("style_match") or {}

    def number(value, default=0.0):
        try:
            value = float(value)
            return min(1.0, max(0.0, value)) if math.isfinite(value) else default
        except (ValueError, TypeError):
            return default

    colour, palette, style_score = components.get("colour"), components.get("palette"), style.get("style_score")
    return [1.0, number(output.qa_score, 0.5), number(colour), number(palette), number(style_score),
            float(colour is not None), float(palette is not None), float(style_score is not None)]


def probability(x, coefficients):
    return 1.0 / (1.0 + np.exp(-np.clip(np.asarray(x) @ np.asarray(coefficients), -30, 30)))


def auc(y, p) -> float:
    positive, negative = np.asarray(p)[y == 1], np.asarray(p)[y == 0]
    return float(np.mean((positive[:, None] > negative) + 0.5 * (positive[:, None] == negative)))


def evaluate(examples: list[dict]) -> tuple[str, list, dict, str]:
    """No promotion on insufficient data, held-out regressions or uncertain AUC improvement."""
    y = np.array([e["label"] for e in examples], dtype=float)
    groups = np.array([str(e["garment_id"]) for e in examples])
    metrics = {"labels": len(examples), "garments": len(set(groups)), "positive": int(y.sum()),
               "negative": int(len(y) - y.sum())}
    if (len(y) < settings.learning_min_labels or len(set(groups)) < settings.learning_min_garments
            or min(metrics["positive"], metrics["negative"]) < settings.learning_min_per_class):
        return "insufficient", [], metrics, "Waiting for more ratings across garments and both positive and negative outcomes."
    valid = np.array([int(hashlib.sha256(g.encode()).hexdigest()[:8], 16) % 5 == 0 for g in groups])
    train = ~valid
    if any(int((y[part] == label).sum()) < 2 for part in (train, valid) for label in (0, 1)):
        return "insufficient", [], metrics, "The garment-held-out split needs both positive and negative ratings."
    x = np.asarray([e["features"] for e in examples], dtype=float)
    weight = np.asarray([e["weight"] for e in examples])
    if x.shape != (len(y), len(FEATURE_NAMES)) or not np.isfinite(x).all():
        return "rejected", [], metrics, "Invalid feature data."
    coef = np.zeros(x.shape[1])
    for _ in range(600):
        error = (probability(x[train], coef) - y[train]) * weight[train]
        ridge = 0.015 * coef
        ridge[0] = 0
        coef -= 0.4 * (x[train].T @ error / weight[train].sum() + ridge)
    predicted = probability(x[valid], coef)
    baseline = x[valid, 1]
    vy, vg = y[valid], groups[valid]
    gain = auc(vy, predicted) - auc(vy, baseline)
    # Resample whole garments, preserving repeated ratings' dependence rather than treating them as independent.
    rng, boot = np.random.default_rng(47), []
    unique = np.unique(vg)
    for _ in range(200):
        take = np.concatenate([np.flatnonzero(vg == g) for g in rng.choice(unique, len(unique), replace=True)])
        if len(np.unique(vy[take])) == 2:
            boot.append(auc(vy[take], predicted[take]) - auc(vy[take], baseline[take]))
    lower = float(np.quantile(boot, 0.025)) if len(boot) >= 100 else -1.0
    brier = float(np.mean((predicted - vy) ** 2))
    constant_brier = float(np.mean((y[train].mean() - vy) ** 2))
    metrics |= {"train": int(train.sum()), "validation": int(valid.sum()), "auc": auc(vy, predicted),
                "baseline_auc": auc(vy, baseline), "auc_gain": gain, "gain_lower_95": lower,
                "brier": brier, "constant_brier": constant_brier}
    if gain < settings.learning_min_auc_gain or lower <= 0 or brier >= constant_brier:
        return "rejected", [], metrics, "The candidate did not reliably improve the held-out QA ranking and calibration."
    return "active", coef.tolist(), metrics, "Validated on held-out garments; improves this workspace's best-shot ranking."
