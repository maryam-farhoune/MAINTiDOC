"""API REST de MaintiDoc.

Lancer :  uvicorn maintidoc.api.main:app --port 8000      Documentation : /docs
"""
from __future__ import annotations

import logging
import math
import re
import tempfile
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.security import APIKeyHeader
from pydantic import BaseModel, Field

from ..config import settings
from ..maintenance.repository import DroitInsuffisant, ErreurMetier, Utilisateur, get_repository
from ..security import LimiteurDebit, identifier, lire_cles
from ..vision.photo import PhotoInvalide, VLMIndisponible

log = logging.getLogger(__name__)
PHOTO_MAX, PDF_MAX = 10 * 1024 * 1024, 30 * 1024 * 1024
limiteur = LimiteurDebit(settings.rate_limit)
limiteur_echecs = LimiteurDebit(20)


@asynccontextmanager
async def demarrage(_: FastAPI):
    if not lire_cles(settings.api_keys):      # lève aussi une erreur si le format est invalide
        log.warning("API_KEYS est vide : toutes les requêtes seront refusées (voir scripts/create_key.py)")
    yield


app = FastAPI(title="MaintiDoc", version="4.0", lifespan=demarrage,
              description="Assistant documentaire de maintenance. N'actionne aucun équipement.")
cle_api = APIKeyHeader(name="X-API-Key", auto_error=False)


# --- services (remplaçables dans les tests) ---
def workflow():
    from ..workflow.graph import get_workflow

    return get_workflow()


_photo = None


def assistant_photo():
    global _photo
    if _photo is None:
        from ..rag.pipeline import PhotoAssistant

        _photo = PhotoAssistant()
    return _photo


# --- sécurité ---
def utilisateur(request: Request, cle: Annotated[str | None, Depends(cle_api)]) -> Utilisateur:
    u = identifier(cle)
    if u is None:
        ip = request.client.host if request.client else "?"
        if limiteur_echecs.attente(ip):
            raise HTTPException(429, "Trop d'échecs d'authentification")
        raise HTTPException(401, "Clé d'API absente ou invalide")
    attente = limiteur.attente(u.nom)
    if attente:
        raise HTTPException(429, "Trop de requêtes", headers={"Retry-After": str(math.ceil(attente))})
    return u


def responsable(u: Annotated[Utilisateur, Depends(utilisateur)]) -> Utilisateur:
    if not u.peut_decider:
        raise HTTPException(403, "Réservé aux responsables")
    return u


Tous = Annotated[Utilisateur, Depends(utilisateur)]
Resp = Annotated[Utilisateur, Depends(responsable)]


@app.middleware("http")
async def proteger(request: Request, suite):
    taille = request.headers.get("content-length")
    if request.method in {"POST", "PUT", "PATCH"}:
        if taille is None or not taille.isdigit():
            return JSONResponse({"detail": "Content-Length obligatoire"}, 411)
        if int(taille) > PDF_MAX + 100_000:
            return JSONResponse({"detail": "Requête trop volumineuse"}, 413)
    rep = await suite(request)
    rep.headers["X-Content-Type-Options"] = "nosniff"
    rep.headers["X-Frame-Options"] = "DENY"
    rep.headers["Referrer-Policy"] = "no-referrer"
    rep.headers["Cache-Control"] = "no-store"
    return rep


def _erreur(code: int):
    async def f(_: Request, exc: Exception):
        return JSONResponse({"detail": str(exc)}, code)
    return f


app.add_exception_handler(ErreurMetier, _erreur(409))
app.add_exception_handler(DroitInsuffisant, _erreur(403))
app.add_exception_handler(PhotoInvalide, _erreur(422))


@app.exception_handler(VLMIndisponible)
async def _vlm(_: Request, exc: Exception):
    log.warning("%s", exc)
    return JSONResponse({"detail": "Analyse d'image indisponible"}, 503)


def _lire(fichier: UploadFile, maximum: int) -> bytes:
    contenu = fichier.file.read(maximum + 1)
    if len(contenu) > maximum:
        raise HTTPException(413, f"Fichier trop volumineux (max {maximum // 1024 // 1024} Mo)")
    return contenu


def _public(rag: dict | None) -> dict | None:
    """Retire les chemins de fichiers internes."""
    return rag and {**rag, "sources": [{k: v for k, v in s.items() if k != "image"} for s in rag["sources"]]}


def _modele(f, *a, **k):
    """Un modèle ou l'index injoignable donne un 503 propre, sans détail interne."""
    try:
        return f(*a, **k)
    except (ErreurMetier, DroitInsuffisant, PhotoInvalide, VLMIndisponible, HTTPException):
        raise
    except Exception as exc:
        log.exception("Service indisponible")
        raise HTTPException(503, "Service de réponse indisponible") from exc


# --- modèles d'entrée ---
class Question(BaseModel):
    question: str = Field(min_length=3, max_length=2000)
    doc_id: str | None = Field(default=None, pattern=r"^[0-9a-f]{12}$")
    canal: Literal["web", "api", "telegram"] = "api"


class Decision(BaseModel):
    approuve: bool
    commentaire: str = Field(default="", max_length=1000)


# --- routes ---
@app.get("/sante")
def sante() -> dict:
    return {"statut": "ok"}


@app.get("/moi")
def moi(u: Tous) -> dict:
    return {"nom": u.nom, "role": u.role}


@app.post("/questions")
def questions(q: Question, u: Tous) -> dict:
    """Question, historique ou demande de ticket : le workflow LangGraph choisit la branche."""
    r = _modele(workflow().demander, q.question, u, canal=q.canal, doc_id=q.doc_id)
    return {**r, "rag": _public(r.get("rag"))}


@app.post("/photos")
def photos(u: Tous, photo: Annotated[UploadFile, File()], question: Annotated[str, Form(max_length=2000)] = "") -> dict:
    """Analyse une photo d'équipement puis cherche la documentation correspondante."""
    from ..workflow.graph import rag_en_dict

    contenu = _lire(photo, PHOTO_MAX)
    a = _modele(lambda: assistant_photo().answer(contenu, question))
    return {"reponse": a.answer, "analyse": a.analyse.model_dump() if a.analyse else None, "rag": _public(rag_en_dict(a))}


@app.get("/equipements")
def equipements(_: Tous) -> list[dict]:
    return get_repository().equipements()


@app.get("/equipements/{code}/historique")
def historique(code: str, _: Tous, limite: int = 10) -> list[dict]:
    return get_repository().historique(code, limite)


@app.get("/tickets")
def tickets(u: Tous, statut: Literal["en_attente", "ouvert", "rejete"] | None = None) -> list[dict]:
    """Un technicien voit ses demandes ; un responsable voit tout."""
    return get_repository().tickets(statut, None if u.peut_decider else u.nom)


@app.post("/tickets/{ticket_id}/decision")
def decision(ticket_id: int, d: Decision, u: Resp) -> dict:
    return workflow().decider(ticket_id, d.approuve, u, d.commentaire)


@app.get("/journal")
def journal(_: Resp, limite: int = 50) -> list[dict]:
    return get_repository().journal(limite)


@app.get("/documents")
def documents(_: Tous) -> list[dict]:
    from ..indexing.store import list_documents

    return list_documents()


@app.post("/documents", status_code=201)
def ajouter_document(u: Resp, fichier: Annotated[UploadFile, File()]) -> dict:
    """Indexe un manuel PDF (responsables uniquement)."""
    from ..indexing.indexer import ingest_pdf

    contenu = _lire(fichier, PDF_MAX)
    if not contenu.startswith(b"%PDF-"):
        raise HTTPException(422, "Le fichier n'est pas un PDF")
    nom = re.sub(r"[^\w.-]+", "_", Path(fichier.filename or "document").name).strip("._")[:100] or "document"
    nom = nom if nom.lower().endswith(".pdf") else nom + ".pdf"
    with tempfile.TemporaryDirectory() as d:
        chemin = Path(d) / nom
        chemin.write_bytes(contenu)
        stats = _modele(ingest_pdf, chemin)
    # le PDF est conservé pour afficher les pages citées dans l'interface web
    settings.pdf_dir.mkdir(parents=True, exist_ok=True)
    (settings.pdf_dir / nom).write_bytes(contenu)
    get_repository().tracer(u.nom, "document_indexe", f"{nom} ({stats['doc_id']})")
    return stats


def _pdf_par_id(doc_id: str) -> Path | None:
    from ..ingestion.pdf_extractor import compute_doc_id

    for p in sorted(settings.pdf_dir.glob("*.pdf")):
        try:
            if compute_doc_id(p) == doc_id:
                return p
        except OSError:
            continue
    return None


@app.get("/documents/{doc_id}/pages/{page}", responses={200: {"content": {"image/png": {}}}})
def page_document(doc_id: str, page: int, _: Tous, element: str | None = None, zoom: float = 1.6):
    """Page d'un manuel en PNG ; `element` surligne l'élément cité (tableau, figure, passage).
    Le surlignage est dessiné en mémoire : le PDF n'est jamais modifié."""
    import pymupdf

    from ..indexing.store import get_element
    from ..ingestion.pdf_extractor import locate_element

    if not re.fullmatch(r"[0-9a-f]{12}", doc_id):
        raise HTTPException(404, "Document introuvable")
    chemin = _pdf_par_id(doc_id)
    if chemin is None:
        raise HTTPException(404, "Document introuvable")
    with pymupdf.open(chemin) as pdf:
        if not 1 <= page <= pdf.page_count:
            raise HTTPException(404, "Page hors limites")
        pg = pdf[page - 1]
        trouve = get_element(doc_id, element) if element else None
        if trouve and int(trouve[1].get("page", 0)) == page:
            for r in locate_element(pg, element, trouve[0]):
                pg.draw_rect(r + (-2, -1, 2, 1), color=None, fill=(0.91, 0.64, 0.09), fill_opacity=0.28,
                             overlay=True)
        z = min(max(zoom, 0.5), 3.0)
        png = pg.get_pixmap(matrix=pymupdf.Matrix(z, z)).tobytes("png")
    return Response(png, media_type="image/png")


# --- interface web (frontend/dist, construit par `npm run build`) ---
_WEB = Path(__file__).resolve().parents[2] / "frontend" / "dist"
if _WEB.exists():
    app.mount("/app", StaticFiles(directory=_WEB, html=True), name="web")
