"""Rendu des pages citées pour l'interface web."""
import pytest
from conftest import PDF, pg_available
from test_etape3 import repo  # noqa: F401
from test_etape4 import CHEF, TECH, client, h  # noqa: F401

needs_pg = pytest.mark.skipif(not pg_available(), reason="PostgreSQL indisponible")


def test_localisation_des_elements():
    import pymupdf

    from maintidoc.ingestion.pdf_extractor import locate_element

    with pymupdf.open(PDF) as pdf:
        assert len(locate_element(pdf[7], "table_p8_1")) == 1
        assert locate_element(pdf[2], "image_p3_1")
        assert locate_element(pdf[0], "x", "Attention Is All You Need\nGoogle Brain")
        assert locate_element(pdf[0], "table_p1_9") == []


@needs_pg
def test_page_citee(client, fakes, monkeypatch):  # noqa: F811
    from maintidoc.api import main as api
    from maintidoc.config import settings
    from maintidoc.indexing.indexer import ingest_pdf

    monkeypatch.setattr(type(settings), "pdf_dir", property(lambda s: PDF.parent))
    doc = ingest_pdf(PDF)["doc_id"]
    url = f"/documents/{doc}/pages/8"
    assert client.get(url).status_code == 401
    r = client.get(url + "?element=table_p8_1", headers=h(TECH))
    assert r.status_code == 200 and r.content[:4] == b"\x89PNG"
    assert r.content != client.get(url, headers=h(TECH)).content      # surlignage visible
    assert client.get(f"/documents/{doc}/pages/99", headers=h(TECH)).status_code == 404
    assert client.get("/documents/zzz/pages/1", headers=h(CHEF)).status_code == 404
    assert api._pdf_par_id("0" * 12) is None
