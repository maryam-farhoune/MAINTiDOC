from conftest import PDF

from maintidoc.ingestion.pdf_extractor import extract_pdf


def test_extract_attention_paper(tmp_path):
    res = extract_pdf(PDF, tmp_path)
    assert len(res.text_docs) == 11
    assert len(res.table_docs) >= 3
    assert len(res.images) >= 2
    titles = " ".join(t.metadata["table_title"] for t in res.table_docs)
    assert "Table 2" in titles
    fig = res.images[0]
    assert fig.path.exists() and fig.caption_hint.startswith("Figure 1")
    for d in res.text_docs + res.table_docs:
        assert {"doc_id", "doc_name", "page", "element_type", "element_id"} <= set(d.metadata)
