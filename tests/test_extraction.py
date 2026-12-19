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


def test_locate_cited_elements():
    import pymupdf

    from maintidoc.ingestion.pdf_extractor import locate_element

    with pymupdf.open(PDF) as pdf:
        assert len(locate_element(pdf[7], "table_p8_1")) == 1           # Table 2
        assert locate_element(pdf[2], "image_p3_1")                      # Figure 1
        assert locate_element(pdf[0], "page_1_chunk0", "Attention Is All You Need\nGoogle Brain")
        assert locate_element(pdf[0], "table_p1_9") == []
