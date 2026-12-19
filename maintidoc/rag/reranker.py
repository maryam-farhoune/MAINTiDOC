"""Reranking des candidats par un cross-encoder multilingue (étape 2).

Le retriever renvoie d'abord une liste large de candidats (texte + CLIP, fusion RRF) ;
le cross-encoder lit chaque couple (question, passage) et les reclasse. Le modèle
par défaut (`cross-encoder/mmarco-mMiniLMv2-L12-H384-v1`, 118 M paramètres) est le
reranker « initial » ; le reranker adapté (maintidoc.finetuning, étape 2) se branche via
RERANKER_MODEL=models/rerankers/maintidoc-reranker-v1.
"""
from __future__ import annotations

import logging
from functools import lru_cache
from typing import Protocol

from ..config import settings

log = logging.getLogger(__name__)


class Reranker(Protocol):
    name: str

    def score(self, query: str, passages: list[str]) -> list[float]: ...


class CrossEncoderReranker:
    def __init__(self, model_name: str = settings.reranker_model, max_length: int = 512):
        from sentence_transformers import CrossEncoder

        self.name = model_name
        self.model = CrossEncoder(model_name, max_length=max_length)

    def score(self, query: str, passages: list[str]) -> list[float]:
        if not passages:
            return []
        return [float(s) for s in self.model.predict([(query, p) for p in passages])]


@lru_cache(maxsize=1)
def get_reranker() -> Reranker:
    return CrossEncoderReranker()


def rerank(query: str, hits: list, k: int, reranker: Reranker | None = None) -> list:
    """Reclasse `hits` et garde les k meilleurs. En cas d'échec du modèle, l'ordre RRF
    est conservé (dégradation explicite dans les journaux, pas d'erreur utilisateur)."""
    if len(hits) <= 1:
        return hits[:k]
    try:
        rr = reranker or get_reranker()
        scores = rr.score(query, [h.content[:2000] for h in hits])
    except Exception as exc:  # noqa: BLE001
        log.warning("Reranker indisponible (%s) -> ordre RRF conservé", exc)
        return hits[:k]
    for h, s in zip(hits, scores):
        h.score = s
        if "rerank" not in h.retrievers:
            h.retrievers.append("rerank")
    return sorted(hits, key=lambda h: h.score, reverse=True)[:k]
