"""Recherche multimodale : texte (BGE-M3) + images (CLIP), fusion par Reciprocal Rank Fusion."""
from __future__ import annotations

from dataclasses import dataclass, field

from llama_index.core import VectorStoreIndex
from llama_index.core.vector_stores import (FilterOperator, MetadataFilter, MetadataFilters,
                                            VectorStoreQuery)

from ..config import settings
from ..indexing.store import get_image_store, get_text_store
from ..models import get_embed_model


@dataclass
class Hit:
    content: str
    score: float
    page: int
    element_type: str          # text | table | image
    element_id: str
    doc_name: str
    doc_id: str
    image_path: str | None = None
    retrievers: list[str] = field(default_factory=list)  # "text", "clip"

    @property
    def ref(self) -> str:
        return f"{self.doc_name}, p.{self.page}, {self.element_id}"


def _hit_from(node, score: float | None, source: str) -> Hit:
    m = node.metadata
    return Hit(content=node.get_content(), score=float(score or 0.0), page=int(m.get("page", 0)),
               element_type=m.get("element_type", "text"), element_id=m.get("element_id", ""),
               doc_name=m.get("doc_name", ""), doc_id=m.get("doc_id", ""),
               image_path=m.get("image_path"), retrievers=[source])


def _filters(doc_id: str | None, element_types: list[str] | None) -> MetadataFilters | None:
    fs = []
    if doc_id:
        fs.append(MetadataFilter(key="doc_id", value=doc_id))
    if element_types:
        fs.append(MetadataFilter(key="element_type", value=element_types, operator=FilterOperator.IN))
    return MetadataFilters(filters=fs) if fs else None


class MultimodalRetriever:
    def __init__(self, top_k: int = settings.top_k, reranker=None):
        self.top_k = top_k
        self.reranker = reranker   # None -> cross-encoder chargé à la demande
        self._index = VectorStoreIndex.from_vector_store(get_text_store(), embed_model=get_embed_model())

    # --- recherche dans l'index texte (passages, tableaux, descriptions d'images) ---
    def search_text(self, query: str, k: int | None = None, doc_id: str | None = None,
                    element_types: list[str] | None = None) -> list[Hit]:
        retriever = self._index.as_retriever(similarity_top_k=k or self.top_k,
                                             filters=_filters(doc_id, element_types))
        return [_hit_from(r.node, r.score, "text") for r in retriever.retrieve(query)]

    # --- recherche texte -> image avec CLIP ---
    def search_images(self, query: str, k: int = 3, doc_id: str | None = None) -> list[Hit]:
        from ..ingestion.image_processing import get_clip_encoder

        vec = get_clip_encoder().embed_text(query)
        res = get_image_store().query(VectorStoreQuery(query_embedding=vec, similarity_top_k=k,
                                                       filters=_filters(doc_id, None)))
        return [_hit_from(n, s, "clip") for n, s in zip(res.nodes or [], res.similarities or [])]

    # --- recherche image -> image avec CLIP (photo d'équipement) ---
    def search_by_image(self, image_path, k: int = 3, doc_id: str | None = None) -> list[Hit]:
        from ..ingestion.image_processing import get_clip_encoder

        vec = get_clip_encoder().embed_images([image_path])[0]
        res = get_image_store().query(VectorStoreQuery(query_embedding=vec, similarity_top_k=k,
                                                       filters=_filters(doc_id, None)))
        return [_hit_from(n, s, "clip") for n, s in zip(res.nodes or [], res.similarities or [])]

    # --- recherche hybride multimodale ---
    def search(self, query: str, k: int | None = None, doc_id: str | None = None,
               use_images: bool = True, rrf_k: int = 60, rerank: bool | None = None) -> list[Hit]:
        """Fusionne les listes texte et CLIP par RRF : score = Σ 1/(rrf_k + rang),
        puis reclasse éventuellement les candidats avec le cross-encoder."""
        k = k or self.top_k
        rerank = settings.use_reranker if rerank is None else rerank
        n_cand = max(k, settings.rerank_candidates) if rerank else k
        fused = self._fuse(query, n_cand, doc_id, use_images, rrf_k)
        if rerank:
            from .reranker import rerank as _rerank

            return _rerank(query, fused, k, self.reranker)
        return fused[:k]

    def _fuse(self, query: str, k: int, doc_id: str | None, use_images: bool,
              rrf_k: int) -> list[Hit]:
        lists = [self.search_text(query, k=k, doc_id=doc_id)]
        if use_images:
            try:
                lists.append(self.search_images(query, k=2, doc_id=doc_id))
            except Exception:  # pas d'image indexée / CLIP indisponible
                pass
        fused: dict[tuple, Hit] = {}
        for hits in lists:
            for rank, h in enumerate(hits, start=1):
                key = (h.doc_id, h.element_id)
                rrf = 1.0 / (rrf_k + rank)
                if key in fused:
                    fused[key].score += rrf
                    fused[key].retrievers += h.retrievers
                else:
                    h.score = rrf
                    fused[key] = h
        return sorted(fused.values(), key=lambda h: h.score, reverse=True)


def format_context(hits: list[Hit]) -> str:
    """Contexte numéroté [S1], [S2]... transmis au LLM, pour des citations vérifiables."""
    blocks = []
    for i, h in enumerate(hits, start=1):
        blocks.append(f"[S{i}] ({h.element_type} — {h.ref})\n{h.content.strip()}")
    return "\n\n".join(blocks) if blocks else "Aucun passage trouvé."
