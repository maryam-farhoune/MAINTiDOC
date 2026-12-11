from maintidoc.rag.reranker import rerank
from maintidoc.rag.retriever import Hit, MultimodalRetriever


class KeywordReranker:
    name = "fake-reranker"

    def score(self, query, passages):
        return [float(sum(w in p for w in query.split())) for p in passages]


class BrokenReranker:
    name = "broken"

    def score(self, query, passages):
        raise RuntimeError("modèle absent")


def _hits():
    texts = ["voyant vert normal", "alarme température voyant orange", "pression huile"]
    return [Hit(content=t, score=1.0 / (i + 1), page=i + 1, element_type="text",
                element_id=f"e{i}", doc_name="d", doc_id="x", retrievers=["text"])
            for i, t in enumerate(texts)]


def test_rerank_reorders_and_truncates():
    out = rerank("voyant orange", _hits(), k=2, reranker=KeywordReranker())
    assert [h.element_id for h in out] == ["e1", "e0"]
    assert "rerank" in out[0].retrievers


def test_rerank_falls_back_to_rrf_order():
    out = rerank("voyant orange", _hits(), k=2, reranker=BrokenReranker())
    assert [h.element_id for h in out] == ["e0", "e1"]


def test_retriever_search_uses_reranker(monkeypatch):
    r = MultimodalRetriever.__new__(MultimodalRetriever)
    r.top_k, r.reranker = 1, KeywordReranker()
    seen = {}

    def fake_fuse(query, k, doc_id, use_images, rrf_k):
        seen["k"] = k
        return _hits()

    monkeypatch.setattr(r, "_fuse", fake_fuse)
    assert r.search("pression huile", rerank=True)[0].element_id == "e2"
    assert seen["k"] >= 15                      # liste large de candidats
    assert r.search("pression huile", rerank=False)[0].element_id == "e0"
