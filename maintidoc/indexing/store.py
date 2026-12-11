"""Accès aux deux tables PGVector :
- data_text_chunks : passages texte, tableaux et descriptions d'images (embeddings BGE-M3)
- data_image_clip  : images (embeddings CLIP)
"""
from __future__ import annotations

from functools import lru_cache

from llama_index.vector_stores.postgres import PGVectorStore
from sqlalchemy import create_engine, text

from ..config import settings

_COMMON = dict(
    host=settings.pg_host, port=settings.pg_port, database=settings.pg_database,
    user=settings.pg_user, password=settings.pg_password,
    hnsw_kwargs={"hnsw_m": 16, "hnsw_ef_construction": 64, "hnsw_ef_search": 40,
                 "hnsw_dist_method": "vector_cosine_ops"},
)


@lru_cache(maxsize=1)
def get_text_store() -> PGVectorStore:
    return PGVectorStore.from_params(table_name=settings.text_table,
                                     embed_dim=settings.embed_dim, **_COMMON)


@lru_cache(maxsize=1)
def get_image_store() -> PGVectorStore:
    return PGVectorStore.from_params(table_name=settings.image_table,
                                     embed_dim=settings.clip_dim, **_COMMON)


@lru_cache(maxsize=1)
def _engine():
    return create_engine(settings.sqlalchemy_url)


def list_documents() -> list[dict]:
    """Documents indexés (nom, id, nombre d'éléments par type)."""
    sql = text(f"""
        SELECT metadata_->>'doc_id' AS doc_id, metadata_->>'doc_name' AS doc_name,
               metadata_->>'element_type' AS etype, count(*) AS n
        FROM data_{settings.text_table} GROUP BY 1, 2, 3 ORDER BY 2
    """)
    try:
        with _engine().connect() as conn:
            rows = conn.execute(sql).fetchall()
    except Exception:  # table pas encore créée
        return []
    docs: dict[str, dict] = {}
    for doc_id, name, etype, n in rows:
        d = docs.setdefault(doc_id, {"doc_id": doc_id, "doc_name": name})
        d[etype] = n
    return list(docs.values())


def get_page_chunks(page: int, doc_id: str | None = None) -> list[str]:
    """Texte brut d'une page (outil « lire la page » de l'agent)."""
    sql = f"""SELECT text FROM data_{settings.text_table}
              WHERE (metadata_->>'page')::int = :page AND metadata_->>'element_type' = 'text'"""
    params = {"page": page}
    if doc_id:
        sql += " AND metadata_->>'doc_id' = :doc_id"
        params["doc_id"] = doc_id
    sql += " ORDER BY id"
    with _engine().connect() as conn:
        return [r[0] for r in conn.execute(text(sql), params).fetchall()]


def get_element(doc_id: str, element_id: str) -> dict | None:
    """Métadonnées d'un élément indexé (chemin d'image, page...)."""
    sql = text(f"""SELECT metadata_ FROM data_{settings.text_table}
                   WHERE metadata_->>'doc_id' = :d AND metadata_->>'element_id' = :e LIMIT 1""")
    try:
        with _engine().connect() as conn:
            row = conn.execute(sql, {"d": doc_id, "e": element_id}).fetchone()
    except Exception:
        return None
    return dict(row[0]) if row else None


def get_element_text(doc_id: str, element_id: str) -> str | None:
    sql = text(f"""SELECT text FROM data_{settings.text_table}
                   WHERE metadata_->>'doc_id' = :d AND metadata_->>'element_id' = :e LIMIT 1""")
    try:
        with _engine().connect() as conn:
            row = conn.execute(sql, {"d": doc_id, "e": element_id}).fetchone()
    except Exception:
        return None
    return row[0] if row else None
