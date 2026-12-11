"""Sorties structurées (Pydantic) partagées par le RAG, l'agent, l'analyse photo et l'API.

Le LLM produit un texte libre avec des citations [Sx] ; ce texte est ensuite
converti en `StructuredAnswer` : seules les citations qui pointent vers des
sources réellement récupérées sont conservées, et les incertitudes sont
explicitées au lieu d'afficher un pourcentage de confiance inventé.
"""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

Status = Literal["answered", "needs_clarification", "not_found"]

NOT_FOUND_MARKERS = ("je ne trouve pas", "aucune source", "pas dans les documents",
                     "i cannot find", "not in the documents")


class Citation(BaseModel):
    index: int = Field(description="Numéro de la source [Sx] dans la réponse")
    document_id: str
    doc_name: str
    page: int
    element_id: str
    element_type: str


class Source(BaseModel):
    """Source récupérée (citée ou non) — affichable par l'interface."""
    index: int
    document_id: str
    doc_name: str
    page: int
    element_id: str
    element_type: str
    content: str
    score: float
    retrievers: list[str] = []
    has_image: bool = False
    cited: bool = False


class ToolCall(BaseModel):
    tool: str
    args: dict = {}
    preview: str = ""


class StructuredAnswer(BaseModel):
    status: Status
    answer: str
    citations: list[Citation] = []
    uncertainties: list[str] = []
    clarification_question: str | None = None
    proposed_action: dict | None = None
    sources: list[Source] = []
    trace: list[ToolCall] = []
    observations: dict | None = None          # analyse photo (VLM)
    versions: dict[str, str] = {}             # modèle, prompt, reranker
    latency_ms: int | None = None


def _source(i: int, h, cited: set[int]) -> Source:
    return Source(index=i, document_id=h.doc_id, doc_name=h.doc_name, page=h.page,
                  element_id=h.element_id, element_type=h.element_type, content=h.content,
                  score=round(float(h.score), 5), retrievers=list(h.retrievers),
                  has_image=bool(h.image_path), cited=i in cited)


def to_structured(rag_answer, versions: dict[str, str] | None = None) -> StructuredAnswer:
    """Convertit un `RAGAnswer` (texte + sources + indices cités) en sortie structurée."""
    hits = rag_answer.sources
    cited = set(rag_answer.cited)
    text = (rag_answer.answer or "").strip()

    citations = [Citation(index=i, document_id=h.doc_id, doc_name=h.doc_name, page=h.page,
                          element_id=h.element_id, element_type=h.element_type)
                 for i, h in enumerate(hits, start=1) if i in cited]

    uncertainties: list[str] = []
    lowered = text.lower()
    if not hits or any(m in lowered for m in NOT_FOUND_MARKERS):
        status: Status = "not_found"
    else:
        status = "answered"
        if not citations:
            uncertainties.append("La réponse ne cite aucune source vérifiable : à confirmer "
                                 "dans la documentation.")

    return StructuredAnswer(
        status=status, answer=text, citations=citations, uncertainties=uncertainties,
        sources=[_source(i, h, cited) for i, h in enumerate(hits, start=1)],
        trace=[ToolCall(tool=t.get("tool", ""), args=t.get("args", {}),
                        preview=t.get("preview", "")) for t in rag_answer.trace],
        versions={"prompt": rag_answer.prompt_version, **(versions or {})},
    )
