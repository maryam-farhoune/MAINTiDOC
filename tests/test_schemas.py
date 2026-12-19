from maintidoc.rag.pipeline import RAGAnswer
from maintidoc.rag.retriever import Hit
from maintidoc.schemas import to_structured


def _hit(i: int, etype: str = "text") -> Hit:
    return Hit(content=f"contenu {i}", score=0.1 * i, page=i, element_type=etype,
               element_id=f"el_{i}", doc_name="doc.pdf", doc_id="abc", retrievers=["text"])


def test_structured_keeps_only_real_citations():
    ans = RAGAnswer(answer="Voir [S1] et [S2].", sources=[_hit(1), _hit(2, "table")], cited=[1, 2],
                    prompt_version="answer_v1")
    out = to_structured(ans, {"llm": "qwen"})
    assert out.status == "answered"
    assert [c.index for c in out.citations] == [1, 2]
    assert out.citations[1].element_type == "table"
    assert out.sources[0].cited and out.versions == {"prompt": "answer_v1", "llm": "qwen"}
    assert not out.uncertainties


def test_structured_flags_uncited_and_not_found():
    uncited = to_structured(RAGAnswer(answer="Réponse sans source.", sources=[_hit(1)]))
    assert uncited.status == "answered" and uncited.uncertainties

    nf = to_structured(RAGAnswer(answer="Je ne trouve pas cette information dans les documents indexés."))
    assert nf.status == "not_found" and not nf.citations
