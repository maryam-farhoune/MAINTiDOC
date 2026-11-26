"""Outils LangChain exposés à l'agent. Toutes les sources retournées sont
numérotées globalement ([S1], [S2]...) dans un collecteur partagé, afin que les
citations de la réponse finale pointent vers des éléments réellement récupérés."""
from __future__ import annotations

from dataclasses import dataclass, field

from langchain_core.tools import BaseTool, tool

from ..indexing.store import get_page_chunks
from ..rag.retriever import Hit, MultimodalRetriever

MAX_CHARS = 1200  # tronque chaque source dans la réponse d'outil (gestion du contexte)


@dataclass
class SourceCollector:
    hits: list[Hit] = field(default_factory=list)

    def add(self, hits: list[Hit]) -> str:
        if not hits:
            return "Aucun résultat. Essaie de reformuler la requête ou un autre outil."
        lines = []
        for h in hits:
            existing = next((i for i, x in enumerate(self.hits, 1)
                             if (x.doc_id, x.element_id) == (h.doc_id, h.element_id)), None)
            if existing is None:
                self.hits.append(h)
                existing = len(self.hits)
            body = h.content.strip()
            if len(body) > MAX_CHARS:
                body = body[:MAX_CHARS] + " […]"
            lines.append(f"[S{existing}] ({h.element_type} — {h.ref})\n{body}")
        return "\n\n".join(lines)


def build_tools(retriever: MultimodalRetriever, collector: SourceCollector,
                doc_id: str | None = None) -> list[BaseTool]:

    @tool
    def search_documents(query: str) -> str:
        """Recherche sémantique hybride (texte + tableaux + figures) dans les documents
        indexés. À utiliser par défaut pour toute question technique."""
        return collector.add(retriever.search(query, doc_id=doc_id))

    @tool
    def search_tables(query: str) -> str:
        """Recherche uniquement dans les tableaux (valeurs numériques, scores, paramètres,
        comparaisons de modèles, caractéristiques)."""
        return collector.add(retriever.search_text(query, k=3, doc_id=doc_id, element_types=["table"]))

    @tool
    def search_figures(query: str) -> str:
        """Recherche des figures, schémas et images (via CLIP et les descriptions générées).
        À utiliser pour les questions sur une architecture, un schéma ou une illustration."""
        hits = retriever.search_text(query, k=3, doc_id=doc_id, element_types=["image"])
        try:
            hits += retriever.search_images(query, k=2, doc_id=doc_id)
        except Exception:
            pass
        uniq = {(h.doc_id, h.element_id): h for h in hits}
        return collector.add(list(uniq.values()))

    @tool
    def read_page(page: int) -> str:
        """Retourne le texte complet d'une page du document (numéro de page à partir de 1).
        Utile quand un passage trouvé est incomplet."""
        chunks = get_page_chunks(page, doc_id)
        if not chunks:
            return f"Page {page} introuvable."
        text = "\n".join(chunks)
        return f"(texte — page {page})\n{text[:MAX_CHARS * 3]}"

    return [search_documents, search_tables, search_figures, read_page]
