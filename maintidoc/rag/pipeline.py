"""Pipeline RAG « classique » (non agentique) : recherche -> contexte -> LLM -> réponse sourcée."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from functools import lru_cache

import yaml
from langchain_core.messages import HumanMessage, SystemMessage

from ..config import settings
from ..models import get_chat_llm
from ..vision.photo import AnalysePhoto, analyser_photo
from .retriever import Hit, MultimodalRetriever, format_context


@lru_cache(maxsize=None)
def load_prompt(name: str) -> dict:
    with open(settings.prompts_dir / f"{name}.yaml", encoding="utf-8") as f:
        return yaml.safe_load(f)


@dataclass
class RAGAnswer:
    answer: str
    sources: list[Hit] = field(default_factory=list)
    cited: list[int] = field(default_factory=list)   # indices [Sx] réellement cités
    prompt_version: str = ""
    trace: list[dict] = field(default_factory=list)  # appels d'outils (mode agent)


def cited_indices(answer: str, n_sources: int) -> list[int]:
    """Vérifie les citations : ne garde que les [Sx] qui existent dans le contexte."""
    found = {int(x) for x in re.findall(r"\[S(\d+)\]", answer)}
    return sorted(i for i in found if 1 <= i <= n_sources)


class RAGPipeline:
    def __init__(self, retriever: MultimodalRetriever | None = None, llm=None,
                 prompt_name: str = "answer_v1"):
        self.retriever = retriever or MultimodalRetriever()
        self.llm = llm or get_chat_llm()
        self.prompt = load_prompt(prompt_name)

    def answer(self, question: str, doc_id: str | None = None, k: int | None = None,
               use_images: bool = True) -> RAGAnswer:
        hits = self.retriever.search(question, k=k, doc_id=doc_id, use_images=use_images)
        if not hits:
            return RAGAnswer("Je ne trouve pas cette information dans les documents indexés.",
                             prompt_version=self.prompt["version"])
        messages = [SystemMessage(self.prompt["system"]),
                    HumanMessage(self.prompt["user"].format(context=format_context(hits), question=question))]
        text = self.llm.invoke(messages).content
        return RAGAnswer(answer=text, sources=hits, cited=cited_indices(text, len(hits)),
                         prompt_version=self.prompt["version"])


@dataclass
class PhotoAnswer(RAGAnswer):
    analyse: AnalysePhoto | None = None


class PhotoAssistant:
    """Photo -> analyse par le VLM -> recherche dans les manuels -> réponse sourcée."""

    def __init__(self, retriever: MultimodalRetriever | None = None, llm=None, vlm=None,
                 prompt_name: str = "photo_v1"):
        self.retriever = retriever or MultimodalRetriever()
        self.llm = llm or get_chat_llm()
        self.vlm = vlm
        self.prompt = load_prompt(prompt_name)

    def answer(self, photo: bytes, question: str = "", doc_id: str | None = None) -> PhotoAnswer:
        analyse = analyser_photo(photo, self.vlm)
        hits = self.retriever.search(analyse.requete_recherche(question), doc_id=doc_id)
        if not hits:
            return PhotoAnswer("Aucun passage de la documentation ne correspond à cette photo.",
                               prompt_version=self.prompt["version"], analyse=analyse)
        question = question.strip() or "Quelles vérifications la documentation recommande-t-elle ?"
        messages = [SystemMessage(self.prompt["system"]),
                    HumanMessage(self.prompt["user"].format(photo=analyse.model_dump_json(indent=1),
                                                            context=format_context(hits), question=question))]
        text = self.llm.invoke(messages).content
        return PhotoAnswer(answer=text, sources=hits, cited=cited_indices(text, len(hits)),
                           prompt_version=self.prompt["version"], analyse=analyse)
