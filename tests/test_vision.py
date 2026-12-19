import pytest
from conftest import PDF, pg_available
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage

from maintidoc.vision.photo_analyzer import PhotoAnalyzer, parse_observations

needs_pg = pytest.mark.skipif(not pg_available(), reason="PostgreSQL/PGVector indisponible")


def test_parse_observations_tolerates_markdown():
    raw = '```json\n{"equipment": "pompe", "visible_text": "P-101", "legible": true}\n```'
    obs = parse_observations(raw)
    assert obs["equipment"] == "pompe" and obs["visible_text"] == ["P-101"]
    assert obs["indicators"] == []
    assert parse_observations("pas de json") is None


def test_illegible_photo_asks_for_clarification(tmp_path):
    photo = tmp_path / "flou.png"
    photo.write_bytes(b"x")
    analyzer = PhotoAnalyzer.__new__(PhotoAnalyzer)
    analyzer.prompt = {"version": "visual_analysis_v1"}
    analyzer.observer = lambda p, q: {"legible": False, "summary": "image floue"}
    out = analyzer.analyze(photo, "Que signifie ce voyant ?")
    assert out.status == "needs_clarification" and out.clarification_question
    assert not out.citations


@needs_pg
def test_photo_analysis_end_to_end(fakes, tmp_path):
    from maintidoc.config import settings
    from maintidoc.indexing.indexer import ingest_pdf
    from maintidoc.rag.retriever import MultimodalRetriever

    stats = ingest_pdf(PDF)
    photo = next((settings.images_dir / stats["doc_id"]).glob("*.png"))

    llm = GenericFakeChatModel(messages=iter([AIMessage("Sur la photo : un schéma. Architecture [S1].")]))
    obs = {"equipment": "schéma", "visible_text": ["Multi-Head Attention"], "indicators": [],
           "legible": True, "summary": "schéma encodeur-décodeur"}
    analyzer = PhotoAnalyzer(retriever=MultimodalRetriever(), llm=llm, observer=lambda p, q: obs)
    out = analyzer.analyze(photo, "Quelle est cette architecture ?")
    assert out.status == "answered" and out.citations[0].index == 1
    assert out.observations == obs
    assert any("clip" in s.retrievers for s in out.sources)
