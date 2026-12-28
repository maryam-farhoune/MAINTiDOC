"""Tests sans modèles lourds : embeddings, CLIP et LLM sont remplacés par des faux.
Les tests d'intégration PGVector sont ignorés si PostgreSQL n'est pas joignable."""
import os
import sys
from pathlib import Path

# Tables dédiées aux tests (ne touche pas l'index réel)
os.environ.setdefault("TEXT_TABLE", "test_text_chunks")
os.environ.setdefault("IMAGE_TABLE", "test_image_clip")
os.environ.setdefault("RERANKER_ENABLED", "false")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import hashlib  # noqa: E402

import pytest  # noqa: E402

PDF = Path(__file__).resolve().parent.parent / "data" / "pdfs" / "attention_is_all_you_need.pdf"


def _vec(text: str, dim: int) -> list[float]:
    """Vecteur déterministe (hash) — suffisant pour tester la plomberie."""
    h = hashlib.sha256(text.encode()).digest()
    v = [((h[i % len(h)] / 255.0) - 0.5) for i in range(dim)]
    n = sum(x * x for x in v) ** 0.5
    return [x / n for x in v]


class FakeClip:
    def embed_images(self, paths):
        return [_vec(str(p), 512) for p in paths]

    def embed_text(self, text):
        return _vec(text, 512)


@pytest.fixture
def fakes(monkeypatch):
    from llama_index.core.embeddings import MockEmbedding

    from maintidoc.indexing import indexer
    from maintidoc.ingestion import image_processing
    from maintidoc.rag import retriever

    emb = MockEmbedding(embed_dim=1024)
    monkeypatch.setattr(indexer, "get_embed_model", lambda: emb)
    monkeypatch.setattr(retriever, "get_embed_model", lambda: emb)
    monkeypatch.setattr(indexer, "get_clip_encoder", lambda: FakeClip())
    monkeypatch.setattr(image_processing, "get_clip_encoder", lambda: FakeClip())
    monkeypatch.setattr(indexer, "describe_image", lambda path, hint="": hint or "figure")


def pg_available() -> bool:
    try:
        from sqlalchemy import create_engine, text

        from maintidoc.config import settings
        with create_engine(settings.sqlalchemy_url).connect() as c:
            c.execute(text("SELECT 1"))
        return True
    except Exception:
        return False
