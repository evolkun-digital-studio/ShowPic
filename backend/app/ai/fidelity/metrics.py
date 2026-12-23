"""Benchmark statistics for fidelity signals (numpy only; scipy/sklearn are not dependencies).

Conventions: a signal score is "higher = more faithful". `acceptable` is the human verdict. Detection metrics treat
UNACCEPTABLE as the positive class (the thing QA must catch), so AUROC/AUPRC are computed on -score.

Pairs from the same garment are correlated (several generations per garment), so confidence intervals use a
garment-cluster bootstrap, and model comparisons use a paired cluster bootstrap of the metric difference: an
improvement whose interval contains 0 is "not statistically credible" (brief section 27).
"""

from __future__ import annotations

from collections.abc import Callable, Sequence

import numpy as np


def rankdata(values: Sequence[float]) -> np.ndarray:
    """Average ranks (1-based), ties share their mean rank."""
    x = np.asarray(values, dtype=float)
    order = np.argsort(x, kind="mergesort")
    ranks = np.empty(len(x), dtype=float)
    sorted_x = x[order]
    i = 0
    while i < len(x):
        j = i
        while j + 1 < len(x) and sorted_x[j + 1] == sorted_x[i]:
            j += 1
        ranks[order[i : j + 1]] = (i + j) / 2 + 1
        i = j + 1
    return ranks


def spearman(x: Sequence[float], y: Sequence[float]) -> float | None:
    if len(x) < 3:
        return None
    rx, ry = rankdata(x), rankdata(y)
    if rx.std() == 0 or ry.std() == 0:
        return None
    return float(np.corrcoef(rx, ry)[0, 1])


def kendall_tau_b(x: Sequence[float], y: Sequence[float]) -> float | None:
    """O(n^2) tau-b; fine for benchmark sizes (hundreds of pairs)."""
    x, y = np.asarray(x, float), np.asarray(y, float)
    n = len(x)
    if n < 3:
        return None
    dx = np.sign(x[:, None] - x[None, :])
    dy = np.sign(y[:, None] - y[None, :])
    iu = np.triu_indices(n, 1)
    dx, dy = dx[iu], dy[iu]
    concordant_minus_discordant = float((dx * dy).sum())
    n0 = len(dx)
    ties_x, ties_y = float((dx == 0).sum()), float((dy == 0).sum())
    denom = np.sqrt((n0 - ties_x) * (n0 - ties_y))
    return None if denom == 0 else concordant_minus_discordant / float(denom)


def auroc(scores: Sequence[float], positive: Sequence[bool]) -> float | None:
    """P(score of a random positive > score of a random negative), ties count half (Mann-Whitney U)."""
    s, p = np.asarray(scores, float), np.asarray(positive, bool)
    n_pos, n_neg = int(p.sum()), int((~p).sum())
    if n_pos == 0 or n_neg == 0:
        return None
    ranks = rankdata(s)
    return float((ranks[p].sum() - n_pos * (n_pos + 1) / 2) / (n_pos * n_neg))


def auprc(scores: Sequence[float], positive: Sequence[bool]) -> float | None:
    """Average precision (step interpolation, as sklearn's average_precision_score)."""
    s, p = np.asarray(scores, float), np.asarray(positive, bool)
    n_pos = int(p.sum())
    if n_pos == 0:
        return None
    order = np.argsort(-s, kind="mergesort")
    s, p = s[order], p[order]
    # group tied scores so ties do not depend on input order
    distinct = np.r_[np.nonzero(np.diff(s))[0], len(s) - 1]
    tp = np.cumsum(p)[distinct]
    fp = (distinct + 1) - tp
    precision = tp / (tp + fp)
    recall = tp / n_pos
    prev_recall = np.r_[0.0, recall[:-1]]
    return float(((recall - prev_recall) * precision).sum())


def detection(scores: Sequence[float], acceptable: Sequence[bool]) -> dict:
    """Unacceptable-garment detection: positive = unacceptable, ranked by -score."""
    neg = -np.asarray(scores, float)
    bad = ~np.asarray(acceptable, bool)
    return {"auroc_unacceptable": auroc(neg, bad), "auprc_unacceptable": auprc(neg, bad),
            "prevalence_unacceptable": float(bad.mean()) if len(bad) else None}


def expected_calibration_error(probabilities: Sequence[float], outcome: Sequence[bool], bins: int = 10) -> float | None:
    """ECE of P(acceptable). Only meaningful for calibrated probabilities (e.g. a fitted logistic), not raw cosines."""
    prob, y = np.asarray(probabilities, float), np.asarray(outcome, float)
    if len(prob) == 0 or prob.min() < 0 or prob.max() > 1:
        return None
    edges = np.linspace(0, 1, bins + 1)
    idx = np.clip(np.digitize(prob, edges[1:-1]), 0, bins - 1)
    ece = 0.0
    for b in range(bins):
        mask = idx == b
        if mask.any():
            ece += mask.mean() * abs(prob[mask].mean() - y[mask].mean())
    return float(ece)


def operating_point(scores, acceptable, severity, threshold: float) -> dict:
    """Decisions at `threshold` (score >= threshold = accept). Severe = major/critical human severity."""
    s = np.asarray(scores, float)
    good = np.asarray(acceptable, bool)
    severe = np.isin(np.asarray(severity), ["major", "critical"])
    accept = s >= threshold
    return {
        "threshold": threshold,
        "severe_false_accepts": int((accept & severe).sum()),
        "severe_false_accept_rate": float((accept & severe).sum() / severe.sum()) if severe.any() else None,
        "false_accepts": int((accept & ~good).sum()),
        "false_rejects": int((~accept & good).sum()),
        "false_reject_rate": float((~accept & good).sum() / good.sum()) if good.any() else None,
    }


def threshold_for_max_severe_fa(scores, severity, max_rate: float = 0.02) -> float | None:
    """Lowest threshold whose severe false-accept rate is <= max_rate (choose on development, apply on validation)."""
    s = np.asarray(scores, float)
    severe = np.isin(np.asarray(severity), ["major", "critical"])
    if not severe.any():
        return None
    for t in np.unique(s):
        if ((s >= t) & severe).sum() / severe.sum() <= max_rate:
            return float(t)
    return float(s.max()) + 1e-9


def cluster_bootstrap(
    stat: Callable[[np.ndarray], float | None], clusters: Sequence[str], *, n: int = 1000, seed: int = 0
) -> list[float] | None:
    """95% percentile interval of stat(indices) resampling whole garments with replacement."""
    clusters = np.asarray(clusters)
    groups = [np.nonzero(clusters == c)[0] for c in np.unique(clusters)]
    if len(groups) < 5:
        return None
    rng = np.random.default_rng(seed)
    values = []
    for _ in range(n):
        idx = np.concatenate([groups[i] for i in rng.integers(0, len(groups), len(groups))])
        v = stat(idx)
        if v is not None and np.isfinite(v):
            values.append(v)
    if len(values) < n // 2:
        return None
    return [float(np.percentile(values, 2.5)), float(np.percentile(values, 97.5))]


def paired_auroc_delta(scores_a, scores_b, acceptable, clusters, *, n: int = 1000, seed: int = 0) -> dict:
    """AUROC(b) - AUROC(a) for unacceptable detection with a paired garment-cluster bootstrap interval."""
    a, b = -np.asarray(scores_a, float), -np.asarray(scores_b, float)
    bad = ~np.asarray(acceptable, bool)

    def delta(idx):
        ra, rb = auroc(a[idx], bad[idx]), auroc(b[idx], bad[idx])
        return None if ra is None or rb is None else rb - ra

    point = delta(np.arange(len(a)))
    ci = cluster_bootstrap(delta, clusters, n=n, seed=seed)
    return {"delta_auroc": point, "ci95": ci, "credible": bool(ci and (ci[0] > 0 or ci[1] < 0))}


def fit_logistic(X: np.ndarray, y: np.ndarray, *, l2: float = 1.0, iters: int = 2000, lr: float = 0.1) -> dict:
    """L2-regularised logistic regression by gradient descent on standardised features. Fit on development only.
    Returns weights in the original feature scale so the combined score is reproducible from the stored JSON."""
    X, y = np.asarray(X, float), np.asarray(y, float)
    mu, sd = X.mean(0), X.std(0)
    sd[sd == 0] = 1.0
    Z = (X - mu) / sd
    w, b = np.zeros(Z.shape[1]), 0.0
    for _ in range(iters):
        p = 1 / (1 + np.exp(-(Z @ w + b)))
        g = p - y
        w -= lr * (Z.T @ g / len(y) + l2 * w / len(y))
        b -= lr * g.mean()
    return {"weights": (w / sd).tolist(), "bias": float(b - (w * mu / sd).sum()), "l2": l2}


def predict_logistic(model: dict, X: np.ndarray) -> np.ndarray:
    z = np.asarray(X, float) @ np.asarray(model["weights"]) + model["bias"]
    return 1 / (1 + np.exp(-z))


def rater_agreement(per_pair_ratings: list[list[tuple[str, float]]]) -> float | None:
    """Mean pairwise Spearman between raters over the pairs both rated: the human ceiling a signal can approach."""
    by_rater: dict[str, dict[int, float]] = {}
    for i, ratings in enumerate(per_pair_ratings):
        for rater, value in ratings:
            by_rater.setdefault(rater, {})[i] = value
    raters = sorted(by_rater)
    values = []
    for i, ra in enumerate(raters):
        for rb in raters[i + 1 :]:
            common = sorted(set(by_rater[ra]) & set(by_rater[rb]))
            if len(common) >= 10:
                r = spearman([by_rater[ra][k] for k in common], [by_rater[rb][k] for k in common])
                if r is not None:
                    values.append(r)
    return float(np.mean(values)) if values else None


def krippendorff_alpha(units: list[list[float]], metric: str = "interval") -> float | None:
    """Krippendorff's alpha over units (one list of rater values per pair; missing ratings simply absent).

    metric "interval" for 1-5 ratings, "nominal" for KEEP/REDO. Units with fewer than two values are not pairable and
    are ignored. 1 = perfect agreement, 0 = chance, < 0 = systematic disagreement. None when not computable."""
    pairable = [np.asarray(u, float) for u in units if len(u) >= 2]
    if not pairable:
        return None
    values = np.concatenate(pairable)
    n = len(values)

    def delta(a: np.ndarray, b: np.ndarray) -> np.ndarray:
        diff = a[:, None] - b[None, :]
        return diff**2 if metric == "interval" else (diff != 0).astype(float)

    observed = sum(delta(u, u).sum() / (len(u) - 1) for u in pairable) / n
    expected = delta(values, values).sum() / (n * (n - 1))
    if expected == 0:
        return 1.0 if observed == 0 else None
    return float(1 - observed / expected)
