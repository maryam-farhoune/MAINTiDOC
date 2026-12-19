"""Métriques de classement (pertinence binaire) et intervalles de confiance."""
from __future__ import annotations

import math
import random


def ndcg_at_k(ranked: list[str], relevant: set[str], k: int = 5) -> float:
    dcg = sum(1.0 / math.log2(i + 2) for i, pid in enumerate(ranked[:k]) if pid in relevant)
    ideal = sum(1.0 / math.log2(i + 2) for i in range(min(len(relevant), k)))
    return dcg / ideal if ideal else 0.0


def mrr_at_k(ranked: list[str], relevant: set[str], k: int = 10) -> float:
    for i, pid in enumerate(ranked[:k]):
        if pid in relevant:
            return 1.0 / (i + 1)
    return 0.0


def recall_at_k(ranked: list[str], relevant: set[str], k: int) -> float:
    return len(set(ranked[:k]) & relevant) / len(relevant) if relevant else 0.0


def hit_at_k(ranked: list[str], relevant: set[str], k: int = 1) -> float:
    return float(any(pid in relevant for pid in ranked[:k]))


def mean(xs: list[float]) -> float:
    return sum(xs) / len(xs) if xs else 0.0


def bootstrap_ci(xs: list[float], n: int = 2000, alpha: float = 0.05, seed: int = 0) -> tuple[float, float]:
    """IC à 95 % de la moyenne par rééchantillonnage des requêtes."""
    if not xs:
        return (0.0, 0.0)
    rng = random.Random(seed)
    means = sorted(mean([xs[rng.randrange(len(xs))] for _ in xs]) for _ in range(n))
    return means[int(n * alpha / 2)], means[int(n * (1 - alpha / 2)) - 1]


def paired_bootstrap_p(a: list[float], b: list[float], n: int = 2000, seed: int = 0) -> float:
    """Proportion des rééchantillonnages où b n'améliore pas a (p unilatéral approché)."""
    if not a:
        return 1.0
    rng = random.Random(seed)
    worse = 0
    for _ in range(n):
        idx = [rng.randrange(len(a)) for _ in a]
        if mean([b[i] - a[i] for i in idx]) <= 0:
            worse += 1
    return worse / n
