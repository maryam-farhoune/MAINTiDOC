"""Pipeline d'indexation : PDF -> éléments (texte/tableaux/images) -> embeddings -> PGVector."""
from __future__ import annotations

import logging
from pathlib import Path
from typing import Callable

from llama_index.core import StorageContext, VectorStoreIndex
from llama_index.core.node_parser import SentenceSplitter
from llama_index.core.schema import NodeRelationship, RelatedNodeInfo, TextNode

from ..config import settings
from ..ingestion.image_processing import describe_image, get_clip_encoder
from ..ingestion.pdf_extractor import ExtractionResult, extract_pdf
from ..models import get_embed_model
from .store import get_image_store, get_text_store

log = logging.getLogger(__name__)
Progress = Callable[[str, float], None]

# Métadonnées exclues du texte envoyé à l'embedding (évite de polluer les vecteurs)
_EXCLUDED = ["doc_id", "element_id", "image_path", "width", "height"]


def _attach(node: TextNode, doc_id: str) -> TextNode:
    """Lie le nœud à son document source -> permet store.delete(doc_id)."""
    node.relationships[NodeRelationship.SOURCE] = RelatedNodeInfo(node_id=doc_id)
    node.excluded_embed_metadata_keys = _EXCLUDED
    node.excluded_llm_metadata_keys = _EXCLUDED
    return node


def build_text_nodes(res: ExtractionResult) -> list[TextNode]:
    splitter = SentenceSplitter(chunk_size=settings.chunk_size, chunk_overlap=settings.chunk_overlap)
    nodes: list[TextNode] = []
    for i, n in enumerate(splitter.get_nodes_from_documents(res.text_docs)):
        n.metadata["element_id"] = f"{n.metadata['element_id']}_chunk{i}"
        nodes.append(_attach(n, res.doc_id))
    # Un tableau = un nœud (on ne coupe pas un tableau au milieu, sauf s'il est énorme)
    big_splitter = SentenceSplitter(chunk_size=settings.chunk_size * 3, chunk_overlap=0)
    for n in big_splitter.get_nodes_from_documents(res.table_docs):
        nodes.append(_attach(n, res.doc_id))
    return nodes


def build_image_nodes(res: ExtractionResult, progress: Progress | None = None
                      ) -> tuple[list[TextNode], list[TextNode]]:
    """Retourne (nœuds 'description d'image' pour l'index texte, nœuds CLIP pour l'index image)."""
    caption_nodes, clip_nodes = [], []
    if not res.images:
        return caption_nodes, clip_nodes
    clip_vectors = get_clip_encoder().embed_images([im.path for im in res.images])
    for k, (im, vec) in enumerate(zip(res.images, clip_vectors), start=1):
        if progress:
            progress(f"Description de l'image {k}/{len(res.images)} (VLM)", 0.4 + 0.3 * k / len(res.images))
        desc = describe_image(im.path, im.caption_hint)
        meta = {"doc_id": res.doc_id, "doc_name": res.doc_name, "page": im.page,
                "element_type": "image", "element_id": im.element_id,
                "image_path": str(im.path), "width": im.width, "height": im.height}
        caption_nodes.append(_attach(TextNode(text=f"[Image page {im.page}] {desc}", metadata=dict(meta)), res.doc_id))
        clip_nodes.append(_attach(TextNode(text=desc, metadata=dict(meta), embedding=vec), res.doc_id))
    return caption_nodes, clip_nodes


def delete_document(doc_id: str) -> None:
    get_text_store().delete(ref_doc_id=doc_id)
    get_image_store().delete(ref_doc_id=doc_id)


def ingest_pdf(pdf_path: str | Path, progress: Progress | None = None, with_images: bool = True) -> dict:
    """Indexe un PDF de bout en bout. Ré-indexer le même fichier remplace l'ancienne version."""
    p = progress or (lambda msg, frac: log.info("[%3d%%] %s", int(frac * 100), msg))
    p("Extraction du texte, des tableaux et des images", 0.05)
    res = extract_pdf(pdf_path, settings.images_dir, settings.min_image_size)

    p("Découpage en passages", 0.2)
    nodes = build_text_nodes(res)

    clip_nodes: list[TextNode] = []
    if with_images and res.images:
        p("Embeddings CLIP des images", 0.3)
        caption_nodes, clip_nodes = build_image_nodes(res, p)
        nodes += caption_nodes

    p("Suppression d'une éventuelle version précédente", 0.75)
    delete_document(res.doc_id)

    p(f"Embeddings texte + écriture PGVector ({len(nodes)} nœuds)", 0.8)
    storage = StorageContext.from_defaults(vector_store=get_text_store())
    VectorStoreIndex(nodes, storage_context=storage, embed_model=get_embed_model(), show_progress=False)
    if clip_nodes:
        get_image_store().add(clip_nodes)

    p("Indexation terminée", 1.0)
    stats = {"doc_id": res.doc_id, "doc_name": res.doc_name, **res.summary(),
             "text_nodes": len(nodes), "clip_nodes": len(clip_nodes)}
    log.info("Indexé : %s", stats)
    return stats
