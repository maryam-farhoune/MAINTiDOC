import pytest
from conftest import PDF, pg_available
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage

from maintidoc.rag.pipeline import cited_indices

needs_pg = pytest.mark.skipif(not pg_available(), reason="PostgreSQL/PGVector indisponible")


class ToolFakeLLM(GenericFakeChatModel):
    def bind_tools(self, tools, **kwargs):
        return self


def test_cited_indices():
    assert cited_indices("A [S1], B [S3] et [S9]", 4) == [1, 3]


@needs_pg
def test_ingest_and_rag(fakes):
    from maintidoc.indexing.indexer import ingest_pdf
    from maintidoc.indexing.store import list_documents
    from maintidoc.rag.pipeline import RAGPipeline
    from maintidoc.rag.retriever import MultimodalRetriever

    stats = ingest_pdf(PDF)
    stats2 = ingest_pdf(PDF)                       # ré-indexation idempotente
    assert stats["text_nodes"] == stats2["text_nodes"]
    doc = next(d for d in list_documents() if d["doc_id"] == stats["doc_id"])
    assert doc["text"] + doc["table"] + doc["image"] == stats["text_nodes"]
    assert doc["table"] >= 3

    r = MultimodalRetriever(top_k=4)
    tables = r.search_text("BLEU", element_types=["table"])
    assert tables and all(h.element_type == "table" for h in tables)
    assert r.search_images("architecture du Transformer", k=2)

    llm = GenericFakeChatModel(messages=iter([AIMessage("Le Transformer [S1].")]))
    ans = RAGPipeline(retriever=r, llm=llm).answer("Qu'est-ce que le Transformer ?")
    assert ans.cited == [1] and ans.sources


@needs_pg
def test_agent_tool_loop(fakes):
    from maintidoc.agent.agent import MaintiDocAgent
    from maintidoc.indexing.indexer import ingest_pdf
    from maintidoc.rag.retriever import MultimodalRetriever

    ingest_pdf(PDF)
    script = iter([
        AIMessage("", tool_calls=[{"name": "search_tables", "args": {"query": "BLEU EN-DE"}, "id": "c1"}]),
        AIMessage("", tool_calls=[{"name": "search_figures", "args": {"query": "architecture"}, "id": "c2"}]),
        AIMessage("Score BLEU 28.4 [S1] ; voir la figure [S4]."),
    ])
    agent = MaintiDocAgent(retriever=MultimodalRetriever(), llm=ToolFakeLLM(messages=script))
    ans = agent.run("Quel score BLEU ?")
    assert [t["tool"] for t in ans.trace] == ["search_tables", "search_figures"]
    assert ans.sources[0].element_type == "table"
    assert 1 in ans.cited
