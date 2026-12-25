"""API FastAPI de MaintiDoc (livrable L1.4, étendue aux étapes 2 et 3).

Lancer :  uvicorn maintidoc.api.main:app --reload --port 8000
Docs   :  http://localhost:8000/docs

Identité : en-tête `X-User-Id` (utilisateurs fictifs de démonstration). Les droits sont
vérifiés côté serveur ; l'étape 4 reliera les comptes Telegram/Discord à ces identités.
"""
from __future__ import annotations

import logging
import shutil
import tempfile
import time
import uuid
from functools import lru_cache
from pathlib import Path
from typing import Literal

from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from ..config import ROOT_DIR, settings
from ..maintenance.service import (PRIORITIES, USERS, ApprovalError, AuthorizationError,
                                   MaintenanceService, NotFoundError, User, draft_to_dict,
                                   get_user)
from ..schemas import StructuredAnswer, to_structured

log = logging.getLogger("maintidoc.api")
MAX_PDF_MB = 50
MAX_PHOTO_MB = 10
PHOTO_TYPES = {"image/jpeg", "image/png", "image/webp"}

app = FastAPI(title="MaintiDoc API", version="0.2.0",
              description="Assistant documentaire multimodal et agentique pour la maintenance. "
                          "Aide documentaire uniquement : ne pilote aucun équipement.")
app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
                   allow_methods=["*"], allow_headers=["*"])


# ------------------------------------------------------------------ dépendances
class Engines:
    """Moteurs chargés à la demande (modèles lourds) ; remplaçables dans les tests."""

    def __init__(self):
        self._rag = self._agent = self._photo = None
        self._retriever = None

    @property
    def retriever(self):
        if self._retriever is None:
            from ..rag.retriever import MultimodalRetriever
            self._retriever = MultimodalRetriever()
        return self._retriever

    @property
    def rag(self):
        if self._rag is None:
            from ..rag.pipeline import RAGPipeline
            self._rag = RAGPipeline(self.retriever)
        return self._rag

    @property
    def agent(self):
        if self._agent is None:
            from ..agent.agent import MaintiDocAgent
            self._agent = MaintiDocAgent(self.retriever)
        return self._agent

    @property
    def photo(self):
        if self._photo is None:
            from ..vision.photo_analyzer import PhotoAnalyzer
            self._photo = PhotoAnalyzer(self.retriever)
        return self._photo


@lru_cache(maxsize=1)
def get_engines() -> Engines:
    return Engines()


@lru_cache(maxsize=1)
def get_maintenance() -> MaintenanceService:
    return MaintenanceService()


def current_user(x_user_id: str | None = Header(default=None)) -> User:
    if not x_user_id:
        raise HTTPException(401, "En-tête X-User-Id manquant.")
    try:
        return get_user(x_user_id)
    except AuthorizationError as exc:
        raise HTTPException(401, str(exc)) from None


def _map_errors(exc: Exception) -> HTTPException:
    if isinstance(exc, AuthorizationError):
        return HTTPException(403, str(exc))
    if isinstance(exc, ApprovalError):
        return HTTPException(409, str(exc))
    if isinstance(exc, NotFoundError):
        return HTTPException(404, str(exc))
    if isinstance(exc, ValueError):
        return HTTPException(422, str(exc))
    log.exception("Erreur interne")
    return HTTPException(503, f"Service indisponible ({type(exc).__name__}). Vérifie que "
                              "PostgreSQL et Ollama sont démarrés.")


# ------------------------------------------------------------------ système
def _ollama_ok() -> bool:
    try:
        import httpx
        return httpx.get(f"{settings.ollama_base_url}/api/tags", timeout=1.5).status_code == 200
    except Exception:
        return False


def _pg_ok() -> bool:
    try:
        from sqlalchemy import text

        from ..indexing.store import _engine
        with _engine().connect() as c:
            c.execute(text("SELECT 1"))
        return True
    except Exception:
        return False


@app.get("/api/health", tags=["système"])
def health():
    return {"status": "ok", "postgres": _pg_ok(), "ollama": _ollama_ok(),
            "models": {"llm": settings.llm_model, "vlm": settings.vlm_model,
                       "embeddings": settings.embed_model, "clip": settings.clip_model,
                       "reranker": settings.reranker_model if settings.use_reranker else None}}


@app.get("/api/users", tags=["système"])
def users():
    """Identités fictives de démonstration (sélecteur de l'interface)."""
    return [{"id": u.id, "name": u.name, "role": u.role, "can_create_ticket": u.can_create_ticket}
            for u in USERS.values()]


# ------------------------------------------------------------------ documents
def _pdf_paths() -> dict[str, Path]:
    from ..ingestion.pdf_extractor import compute_doc_id
    out = {}
    for p in sorted(settings.pdf_dir.glob("*.pdf")):
        try:
            out[compute_doc_id(p)] = p
        except OSError:
            continue
    return out


@app.get("/api/documents", tags=["documents"])
def documents(_: User = Depends(current_user)):
    from ..indexing.store import list_documents
    files = _pdf_paths()
    docs = list_documents()
    for d in docs:
        p = files.get(d["doc_id"])
        d["pages"] = _page_count(p) if p else None
    return docs


def _page_count(path: Path) -> int | None:
    try:
        import pymupdf
        with pymupdf.open(path) as pdf:
            return pdf.page_count
    except Exception:
        return None


@app.post("/api/documents", tags=["documents"])
def upload_document(file: UploadFile = File(...), with_images: bool = Form(True),
                    user: User = Depends(current_user)):
    if user.role == "lecteur":
        raise HTTPException(403, "Le rôle lecteur ne peut pas indexer de document.")
    name = Path(file.filename or "").name
    if not name.lower().endswith(".pdf"):
        raise HTTPException(422, "Seuls les fichiers PDF sont acceptés.")
    data = file.file.read(MAX_PDF_MB * 1024 * 1024 + 1)
    if len(data) > MAX_PDF_MB * 1024 * 1024:
        raise HTTPException(413, f"PDF limité à {MAX_PDF_MB} Mo.")
    if not data.startswith(b"%PDF"):
        raise HTTPException(422, "Le fichier n'est pas un PDF valide.")
    settings.pdf_dir.mkdir(parents=True, exist_ok=True)
    path = settings.pdf_dir / name
    path.write_bytes(data)
    try:
        from ..indexing.indexer import ingest_pdf
        return ingest_pdf(path, with_images=with_images)
    except Exception as exc:  # noqa: BLE001
        raise _map_errors(exc) from exc


@app.delete("/api/documents/{doc_id}", tags=["documents"])
def delete_document(doc_id: str, user: User = Depends(current_user)):
    if user.role != "responsable":
        raise HTTPException(403, "Seul un responsable peut supprimer un document.")
    from ..indexing.indexer import delete_document as _delete
    _delete(doc_id)
    return {"deleted": doc_id}


@app.get("/api/documents/{doc_id}/pages/{page}", tags=["documents"],
         responses={200: {"content": {"image/png": {}}}})
def page_image(doc_id: str, page: int, zoom: float = 1.6, highlight: str | None = None,
               _: User = Depends(current_user)):
    """Rendu PNG d'une page : l'interface affiche la page citée à côté de la réponse.
    `highlight=<element_id>` surligne l'élément cité (tableau, figure ou passage)."""
    import pymupdf

    from ..indexing.store import get_element, get_element_text
    from ..ingestion.pdf_extractor import locate_element
    path = _pdf_paths().get(doc_id)
    if path is None:
        raise HTTPException(404, "Document introuvable.")
    with pymupdf.open(path) as pdf:
        if not 1 <= page <= pdf.page_count:
            raise HTTPException(404, "Page hors limites.")
        pg = pdf[page - 1]
        meta = get_element(doc_id, highlight) if highlight else None
        if meta and int(meta.get("page", 0)) == page:
            # dessin sur le document ouvert en mémoire uniquement (le PDF n'est pas modifié)
            for r in locate_element(pg, highlight, get_element_text(doc_id, highlight) or ""):
                pg.draw_rect(r + (-2, -1, 2, 1), color=None, fill=(0.91, 0.64, 0.09),
                             fill_opacity=0.28, overlay=True)
        zoom = min(max(zoom, 0.5), 3.0)
        png = pg.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom)).tobytes("png")
    return Response(png, media_type="image/png", headers={"Cache-Control": "max-age=3600"})


@app.get("/api/documents/{doc_id}/elements/{element_id}/image", tags=["documents"])
def element_image(doc_id: str, element_id: str, _: User = Depends(current_user)):
    from ..indexing.store import get_element
    meta = get_element(doc_id, element_id)
    if not meta or not meta.get("image_path"):
        raise HTTPException(404, "Image introuvable.")
    path = Path(meta["image_path"]).resolve()
    if settings.images_dir.resolve() not in path.parents or not path.exists():
        raise HTTPException(404, "Image introuvable.")
    return FileResponse(path, media_type="image/png")


# ------------------------------------------------------------------ questions
class AskRequest(BaseModel):
    question: str = Field(min_length=1, max_length=2000)
    mode: Literal["agent", "rag"] = "agent"
    doc_id: str | None = None
    rerank: bool | None = None
    history: list[tuple[str, str]] = Field(default_factory=list, max_length=20)


def _versions(extra: dict | None = None) -> dict:
    v = {"llm": settings.llm_model, "embeddings": settings.embed_model}
    if settings.use_reranker:
        v["reranker"] = settings.reranker_model
    return {**v, **(extra or {})}


@app.post("/api/ask", response_model=StructuredAnswer, tags=["questions"])
def ask(req: AskRequest, _: User = Depends(current_user), engines: Engines = Depends(get_engines)):
    t0 = time.perf_counter()
    try:
        if req.mode == "agent":
            raw = engines.agent.run(req.question, history=req.history, doc_id=req.doc_id)
        else:
            raw = engines.rag.answer(req.question, doc_id=req.doc_id, rerank=req.rerank)
    except Exception as exc:  # noqa: BLE001
        raise _map_errors(exc) from exc
    out = to_structured(raw, _versions({"mode": req.mode}))
    out.latency_ms = int((time.perf_counter() - t0) * 1000)
    return out


@app.post("/api/analyze", response_model=StructuredAnswer, tags=["questions"])
def analyze(photo: UploadFile = File(...), question: str = Form(""), doc_id: str | None = Form(None),
            _: User = Depends(current_user), engines: Engines = Depends(get_engines)):
    if photo.content_type not in PHOTO_TYPES:
        raise HTTPException(422, "Formats acceptés : JPEG, PNG, WebP.")
    data = photo.file.read(MAX_PHOTO_MB * 1024 * 1024 + 1)
    if len(data) > MAX_PHOTO_MB * 1024 * 1024:
        raise HTTPException(413, f"Photo limitée à {MAX_PHOTO_MB} Mo.")
    t0 = time.perf_counter()
    tmp = Path(tempfile.mkdtemp(prefix="maintidoc_"))
    path = tmp / f"{uuid.uuid4().hex}{Path(photo.filename or '.jpg').suffix[:5] or '.jpg'}"
    try:
        path.write_bytes(data)
        out = engines.photo.analyze(path, question[:2000], doc_id=doc_id or None)
    except Exception as exc:  # noqa: BLE001
        raise _map_errors(exc) from exc
    finally:
        shutil.rmtree(tmp, ignore_errors=True)     # la photo n'est pas conservée
    out.latency_ms = int((time.perf_counter() - t0) * 1000)
    return out


# ------------------------------------------------------------------ maintenance
@app.get("/api/equipment", tags=["maintenance"])
def equipment(user: User = Depends(current_user), svc: MaintenanceService = Depends(get_maintenance)):
    return svc.list_equipment(user.id)


@app.get("/api/equipment/{equipment_id}/history", tags=["maintenance"])
def equipment_history(equipment_id: str, user: User = Depends(current_user),
                      svc: MaintenanceService = Depends(get_maintenance)):
    try:
        return svc.get_equipment_history(user.id, equipment_id)
    except Exception as exc:  # noqa: BLE001
        raise _map_errors(exc) from exc


@app.get("/api/equipment/{equipment_id}/tickets", tags=["maintenance"])
def equipment_tickets(equipment_id: str, user: User = Depends(current_user),
                      svc: MaintenanceService = Depends(get_maintenance)):
    try:
        return svc.get_open_tickets(user.id, equipment_id)
    except Exception as exc:  # noqa: BLE001
        raise _map_errors(exc) from exc


class TicketContent(BaseModel):
    equipment_id: str
    title: str = Field(min_length=3, max_length=200)
    description: str = Field(min_length=3, max_length=4000)
    priority: Literal[PRIORITIES] = "normale"  # type: ignore[valid-type]


class TicketApproval(TicketContent):
    approval_token: str


@app.post("/api/tickets/draft", tags=["maintenance"])
def draft_ticket(body: TicketContent, user: User = Depends(current_user),
                 svc: MaintenanceService = Depends(get_maintenance)):
    """Prépare un brouillon + jeton d'approbation lié à ce contenu exact et à cet utilisateur."""
    try:
        return draft_to_dict(svc.draft_ticket(user.id, body.equipment_id, body.title,
                                              body.description, body.priority))
    except Exception as exc:  # noqa: BLE001
        raise _map_errors(exc) from exc


@app.post("/api/tickets", tags=["maintenance"])
def create_ticket(body: TicketApproval, user: User = Depends(current_user),
                  svc: MaintenanceService = Depends(get_maintenance)):
    """Crée le ticket après approbation explicite (refus si le contenu a changé)."""
    try:
        return svc.create_ticket(user.id, body.equipment_id, body.title, body.description,
                                 body.approval_token, body.priority)
    except Exception as exc:  # noqa: BLE001
        raise _map_errors(exc) from exc


@app.get("/api/audit", tags=["maintenance"])
def audit(user: User = Depends(current_user), svc: MaintenanceService = Depends(get_maintenance)):
    if user.role != "responsable":
        raise HTTPException(403, "Journal réservé aux responsables.")
    return svc.audit_log()


# ------------------------------------------------------------------ workflow LangGraph (étape 3)
@lru_cache(maxsize=1)
def get_workflow():
    from ..workflow.gateway import ServiceGateway
    from ..workflow.graph import MaintenanceWorkflow

    def answer_fn(question: str) -> dict:
        return to_structured(get_engines().rag.answer(question), _versions({"mode": "workflow"})).model_dump()

    return MaintenanceWorkflow(gateway=ServiceGateway(get_maintenance()), answer_fn=answer_fn)


class WorkflowRequest(BaseModel):
    message: str = Field(min_length=1, max_length=2000)


class WorkflowDecision(BaseModel):
    decision: Literal["approve", "edit", "cancel"]
    title: str | None = Field(default=None, max_length=200)
    description: str | None = Field(default=None, max_length=4000)
    priority: Literal[PRIORITIES] | None = None  # type: ignore[valid-type]


@app.post("/api/workflow", tags=["workflow"])
def workflow_start(body: WorkflowRequest, user: User = Depends(current_user), wf=Depends(get_workflow)):
    """Question, historique ou ticket : le graphe s'arrête avant toute création (status
    `awaiting_approval`) et attend `POST /api/workflow/{thread_id}/resume`."""
    try:
        return wf.start(user.id, body.message)
    except Exception as exc:  # noqa: BLE001
        raise _map_errors(exc) from exc


@app.post("/api/workflow/{thread_id}/resume", tags=["workflow"])
def workflow_resume(thread_id: str, body: WorkflowDecision, user: User = Depends(current_user),
                    wf=Depends(get_workflow)):
    if wf.owner(thread_id) != user.id:   # un fil ne peut être repris que par son auteur
        raise HTTPException(404, "Fil de discussion introuvable.")
    try:
        return wf.resume(thread_id, body.model_dump(exclude_none=True))
    except Exception as exc:  # noqa: BLE001
        raise _map_errors(exc) from exc


@app.get("/api/workflow/graph", tags=["workflow"])
def workflow_graph(wf=Depends(get_workflow)):
    return {"mermaid": wf.mermaid()}


# ------------------------------------------------------------------ messagerie (étape 4)
@app.post("/api/messaging/link-code", tags=["messagerie"])
def messaging_link_code(user: User = Depends(current_user)):
    """Code à usage court (10 min) à envoyer au bot : `/start <code>`."""
    from ..bot.linking import CODE_TTL, make_link_code
    return {"code": make_link_code(user.id), "expires_in": CODE_TTL,
            "command": f"/start {make_link_code(user.id)}"}


# ------------------------------------------------------------------ interface web
_DIST = ROOT_DIR / "frontend" / "dist"
if _DIST.exists():
    app.mount("/", StaticFiles(directory=_DIST, html=True), name="frontend")
