"""Extraction multimodale d'un PDF : texte, tableaux et images.

- Texte   : lecteur LlamaIndex `PyMuPDFReader` (un Document par page).
- Tableaux: `page.find_tables()` de PyMuPDF, convertis en Markdown.
- Images  : images raster de chaque page enregistrées en PNG + légende
            ("Figure N: ...") retrouvée dans le texte de la page.

Chaque élément conserve ses métadonnées : doc_id, doc_name, page,
element_type, element_id (exigence de citations vérifiables).
"""
from __future__ import annotations

import hashlib
import re
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

import pymupdf
from llama_index.core import Document
from llama_index.readers.file import PyMuPDFReader

# Légende = "Figure N:" jusqu'à la première phrase terminée par un retour à la ligne.
FIGURE_CAPTION_RE = re.compile(r"(Figure\s+\d+\s*:.{0,300}?\.)(?=\n|$)", re.S | re.I)


@dataclass
class ExtractedImage:
    path: Path
    page: int
    element_id: str
    width: int
    height: int
    caption_hint: str = ""        # légende trouvée dans le texte de la page
    page_text: str = ""           # contexte pour la description par le VLM


@dataclass
class ExtractionResult:
    doc_id: str
    doc_name: str
    text_docs: list[Document] = field(default_factory=list)
    table_docs: list[Document] = field(default_factory=list)
    images: list[ExtractedImage] = field(default_factory=list)

    def summary(self) -> dict:
        return {"pages": len(self.text_docs), "tables": len(self.table_docs),
                "images": len(self.images)}


def compute_doc_id(pdf_path: Path) -> str:
    """Identifiant stable = hash du contenu (ré-indexer le même PDF remplace l'ancien)."""
    return hashlib.sha1(Path(pdf_path).read_bytes()).hexdigest()[:12]


def clean_text(text: str) -> str:
    """NFKC : décompose les ligatures typographiques (« ﬁ » -> « fi ») qui cassent la
    recherche lexicale et les embeddings, et normalise les espaces insécables."""
    return unicodedata.normalize("NFKC", text).strip()


def _base_meta(doc_id: str, doc_name: str, page: int, etype: str, eid: str) -> dict:
    return {"doc_id": doc_id, "doc_name": doc_name, "page": page,
            "element_type": etype, "element_id": eid}


def extract_text(pdf_path: Path, doc_id: str, doc_name: str) -> list[Document]:
    docs = PyMuPDFReader().load_data(file_path=str(pdf_path))
    out = []
    for d in docs:
        page = int(d.metadata.get("source", 0))
        text = clean_text(d.text)
        if not text:
            continue
        out.append(Document(text=text, metadata=_base_meta(doc_id, doc_name, page, "text", f"page_{page}")))
    return out


def extract_tables(pdf: pymupdf.Document, doc_id: str, doc_name: str) -> list[Document]:
    out = []
    for page in pdf:
        pno = page.number + 1
        try:
            tables = page.find_tables().tables
        except Exception:  # certaines pages mal formées font échouer la détection
            continue
        for i, tab in enumerate(tables, start=1):
            md = clean_text(tab.to_markdown() or "")
            if len(md) < 20:
                continue
            title = _nearest_table_title(page.get_text())
            body = f"{title}\n\n{md}" if title else md
            meta = _base_meta(doc_id, doc_name, pno, "table", f"table_p{pno}_{i}")
            meta["table_title"] = title
            out.append(Document(text=body, metadata=meta))
    return out


def _nearest_table_title(page_text: str) -> str:
    m = re.search(r"(Table(?:au)?\s+\d+\s*:.{0,200}?)(?:\n|$)", page_text, re.I)
    return m.group(1).strip() if m else ""


def extract_images(pdf: pymupdf.Document, doc_id: str, doc_name: str,
                   out_dir: Path, min_size: int = 80) -> list[ExtractedImage]:
    out_dir = Path(out_dir) / doc_id
    out_dir.mkdir(parents=True, exist_ok=True)
    images: list[ExtractedImage] = []
    seen: set[int] = set()
    for page in pdf:
        pno = page.number + 1
        page_text = page.get_text()
        captions = [c.strip().replace("\n", " ") for c in FIGURE_CAPTION_RE.findall(page_text)]
        for idx, info in enumerate(page.get_images(full=True), start=1):
            xref = info[0]
            if xref in seen:
                continue
            seen.add(xref)
            pix = pymupdf.Pixmap(pdf, xref)
            if pix.width < min_size or pix.height < min_size:
                continue
            if pix.n - pix.alpha >= 4:          # CMYK -> RGB
                pix = pymupdf.Pixmap(pymupdf.csRGB, pix)
            eid = f"image_p{pno}_{idx}"
            path = out_dir / f"{eid}.png"
            pix.save(path)
            images.append(ExtractedImage(
                path=path, page=pno, element_id=eid, width=pix.width, height=pix.height,
                caption_hint=" | ".join(captions), page_text=page_text[:1500]))
    return images


def extract_pdf(pdf_path: str | Path, images_dir: Path, min_image_size: int = 80) -> ExtractionResult:
    pdf_path = Path(pdf_path)
    doc_id = compute_doc_id(pdf_path)
    doc_name = pdf_path.name
    res = ExtractionResult(doc_id=doc_id, doc_name=doc_name)
    res.text_docs = extract_text(pdf_path, doc_id, doc_name)
    with pymupdf.open(pdf_path) as pdf:
        res.table_docs = extract_tables(pdf, doc_id, doc_name)
        res.images = extract_images(pdf, doc_id, doc_name, images_dir, min_image_size)
    return res


def locate_element(page: pymupdf.Page, element_id: str, content: str = "") -> list[pymupdf.Rect]:
    """Zones d'un élément indexé sur sa page (pour surligner la source citée).

    - tableau `table_p{p}_{i}`  -> bbox du i-ème tableau détecté ;
    - image   `image_p{p}_{i}`  -> emplacement(s) de la i-ème image ;
    - passage                   -> recherche des lignes du passage dans la page.
    """
    m = re.match(r"table_p\d+_(\d+)$", element_id)
    if m:
        try:
            tables = page.find_tables().tables
            return [pymupdf.Rect(tables[int(m.group(1)) - 1].bbox)]
        except Exception:
            return []
    m = re.match(r"image_p\d+_(\d+)$", element_id)
    if m:
        imgs = page.get_images(full=True)
        idx = int(m.group(1)) - 1
        return list(page.get_image_rects(imgs[idx][0])) if 0 <= idx < len(imgs) else []
    rects: list[pymupdf.Rect] = []
    for line in content.splitlines():
        line = line.strip()
        if len(line) < 12:
            continue
        rects += page.search_for(line[:60])
        if len(rects) > 80:
            break
    return rects
