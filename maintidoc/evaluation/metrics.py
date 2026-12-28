"""Métriques de classement : nDCG@k, MRR@k, rappel@k (pertinence binaire)."""
from __future__ import annotations

import math


def ndcg_at_k(classement: list[str], pertinents: set[str], k: int = 5) -> float:
    dcg = sum(1 / math.log2(r + 1) for r, x in enumerate(classement[:k], 1) if x in pertinents)
    ideal = sum(1 / math.log2(r + 1) for r in range(1, min(len(pertinents), k) + 1))
    return dcg / ideal if ideal else 0.0


def mrr_at_k(classement: list[str], pertinents: set[str], k: int = 10) -> float:
    return next((1 / r for r, x in enumerate(classement[:k], 1) if x in pertinents), 0.0)


def recall_at_k(classement: list[str], pertinents: set[str], k: int) -> float:
    return len(set(classement[:k]) & pertinents) / len(pertinents) if pertinents else 0.0


def evaluer(classements: list[list[str]], pertinents: list[set[str]]) -> dict[str, float]:
    """Moyenne sur toutes les questions. Un passage absent du classement compte 0."""
    n = len(classements)
    if not n or n != len(pertinents):
        raise ValueError("il faut autant de classements que de questions, et au moins une question")
    paires = list(zip(classements, pertinents))
    return {
        "nDCG@5": sum(ndcg_at_k(c, p, 5) for c, p in paires) / n,
        "MRR@10": sum(mrr_at_k(c, p, 10) for c, p in paires) / n,
        "Rappel@1": sum(recall_at_k(c, p, 1) for c, p in paires) / n,
        "Rappel@5": sum(recall_at_k(c, p, 5) for c, p in paires) / n,
    }
