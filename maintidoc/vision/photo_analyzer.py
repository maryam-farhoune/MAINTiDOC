"""Analyse d'une photographie d'équipement (étape 2).

1. Le VLM (Qwen2.5-VL via Ollama) décrit ce qui est visible -> observations JSON.
2. Recherche documentaire : texte (question + observations) ET image→image (CLIP),
   fusion des deux listes.
3. Le LLM répond en séparant observations visuelles et faits sourcés [Sx].
4. Photo illisible / équipement non identifiable -> demande de clarification explicite.
"""
from __future__ import annotations

import json
import logging
import re
from pathlib import Path

from langchain_core.messages import HumanMessage, SystemMessage

from ..config import settings
from ..models import get_chat_llm
from ..rag.pipeline import RAGAnswer, cited_indices, load_prompt
from ..rag.retriever import Hit, MultimodalRetriever, format_context
from ..schemas import StructuredAnswer, to_structured

log = logging.getLogger(__name__)

CLARIFY_QUESTION = ("La photo ne permet pas d'identifier l'équipement. Pouvez-vous reprendre "
                    "une photo nette et bien éclairée, idéalement de la plaque signalétique ?")


def parse_observations(raw: str) -> dict | None:
    """Extrait le premier objet JSON de la réponse du VLM (tolère ```json ... ```)."""
    m = re.search(r"\{.*\}", raw or "", re.S)
    if not m:
        return None
    try:
        obs = json.loads(m.group(0))
    except json.JSONDecodeError:
        return None
    if not isinstance(obs, dict):
        return None
    obs.setdefault("legible", True)
    for key in ("visible_text", "indicators"):
        if not isinstance(obs.get(key), list):
            obs[key] = [obs[key]] if obs.get(key) else []
    return obs


def observe_photo(photo_path: Path, question: str, prompt: dict) -> dict | None:
    """Observations visuelles par le VLM, ou None si le VLM est indisponible."""
    try:
        import ollama

        client = ollama.Client(host=settings.ollama_base_url)
        resp = client.chat(model=settings.vlm_model, options={"temperature": 0.0},
                           messages=[{"role": "user", "images": [str(photo_path)],
                                      "content": prompt["observe"].format(question=question)}])
        return parse_observations(resp["message"]["content"])
    except Exception as exc:  # noqa: BLE001
        log.warning("VLM indisponible pour l'analyse photo (%s)", exc)
        return None


def _obs_query(question: str, obs: dict | None) -> str:
    if not obs:
        return question
    parts = [question, obs.get("equipment") or "", obs.get("summary") or "",
             " ".join(map(str, obs.get("visible_text", []))),
             " ".join(map(str, obs.get("indicators", [])))]
    return " ".join(p for p in parts if p).strip()


def _format_obs(obs: dict | None) -> str:
    if not obs:
        return "Aucune observation visuelle disponible (VLM indisponible)."
    return json.dumps(obs, ensure_ascii=False, indent=2)


class PhotoAnalyzer:
    def __init__(self, retriever: MultimodalRetriever | None = None, llm=None, observer=None,
                 prompt_name: str = "visual_analysis_v1"):
        self.retriever = retriever or MultimodalRetriever()
        self.llm = llm or get_chat_llm()
        self.prompt = load_prompt(prompt_name)
        self.observer = observer or (lambda path, q: observe_photo(path, q, self.prompt))

    def _search(self, query: str, photo_path: Path, doc_id: str | None, k: int) -> list[Hit]:
        hits = self.retriever.search(query, k=k, doc_id=doc_id)
        try:
            similar = self.retriever.search_by_image(photo_path, k=2, doc_id=doc_id)
        except Exception as exc:  # noqa: BLE001
            log.info("Recherche image→image indisponible (%s)", exc)
            similar = []
        seen = {(h.doc_id, h.element_id) for h in hits}
        hits += [h for h in similar if (h.doc_id, h.element_id) not in seen]
        return hits

    def analyze(self, photo_path: str | Path, question: str = "", doc_id: str | None = None,
                k: int | None = None) -> StructuredAnswer:
        photo_path = Path(photo_path)
        question = question.strip() or "Qu'est-ce que cet équipement et que disent les documents à son sujet ?"
        obs = self.observer(photo_path, question)
        versions = {"vlm": settings.vlm_model, "llm": settings.llm_model}

        if obs is not None and not obs.get("legible", True):
            return StructuredAnswer(
                status="needs_clarification", answer="La photo est difficilement exploitable.",
                uncertainties=["Photo floue, sombre ou équipement non identifiable."],
                clarification_question=CLARIFY_QUESTION, observations=obs,
                versions={"prompt": self.prompt["version"], **versions})

        hits = self._search(_obs_query(question, obs), photo_path, doc_id, k or settings.top_k)
        if not hits:
            text = "Je ne trouve pas cette information dans les documents indexés."
        else:
            messages = [SystemMessage(self.prompt["system"]),
                        HumanMessage(self.prompt["user"].format(
                            observations=_format_obs(obs), context=format_context(hits),
                            question=question))]
            text = self.llm.invoke(messages).content

        out = to_structured(RAGAnswer(answer=text, sources=hits, cited=cited_indices(text, len(hits)),
                                      prompt_version=self.prompt["version"]), versions)
        out.observations = obs
        if obs is None:
            out.uncertainties.append("Analyse visuelle indisponible : réponse fondée sur la "
                                     "question seule.")
        if any("clip" in h.retrievers for h in hits):
            out.uncertainties.append("Des figures ont été trouvées par similarité visuelle : "
                                     "une ressemblance ne confirme pas un diagnostic.")
        return out
