"""Interface Streamlit MaintiDoc.

Lancer :  streamlit run app.py
"""
from __future__ import annotations

import logging
from pathlib import Path

import streamlit as st

from maintidoc.config import settings
from maintidoc.maintenance.repository import DroitInsuffisant, ErreurMetier, Utilisateur

logging.basicConfig(level=logging.INFO)
st.set_page_config(page_title="MaintiDoc", page_icon="🛠️", layout="wide")
log = logging.getLogger("maintidoc.app")
BADGES = {"text": "📝", "table": "📊", "image": "🖼️"}
STATUTS = {"en_attente": "🟠 En attente", "ouvert": "🟢 Ouvert", "rejete": "⚪ Rejeté"}


@st.cache_resource(show_spinner="Chargement des modèles…")
def moteurs():
    from maintidoc.rag.pipeline import PhotoAssistant, RAGPipeline
    from maintidoc.rag.retriever import MultimodalRetriever

    r = MultimodalRetriever()
    return RAGPipeline(r), PhotoAssistant(r)


def workflow():
    from maintidoc.workflow.graph import get_workflow

    return get_workflow()


def depot():
    from maintidoc.maintenance.repository import get_repository

    return get_repository()


def afficher_sources(rag: dict | None) -> None:
    if not rag or not rag["sources"]:
        return
    citees = set(rag["citees"])
    with st.expander(f"Sources ({len(rag['sources'])}) — citées : {', '.join(f'S{i}' for i in sorted(citees)) or 'aucune'}"):
        for s in rag["sources"]:
            st.markdown(f"{'✅' if s['n'] in citees else '▫️'} **[S{s['n']}]** {BADGES.get(s['type'], '•')} "
                        f"{s['document']}, **page {s['page']}** · `{s['element']}`")
            if s["image"] and Path(s["image"]).exists():
                st.image(s["image"], width=320)
            (st.markdown if s["type"] == "table" else st.caption)(s["extrait"][:1500 if s["type"] == "table" else 600])
    if rag["outils"]:
        with st.expander("Outils appelés par l'agent"):
            for t in rag["outils"]:
                st.code(f"{t['tool']}({t['args']})", language="python")


def connexion() -> Utilisateur | None:
    """Même clé d'accès que l'API. Sans clé configurée : consultation locale, sans décision possible."""
    from maintidoc.security import identifier

    if not settings.api_keys:
        st.info("Mode local sans comptes : l'approbation des tickets est désactivée (voir `scripts/create_key.py`).")
        return Utilisateur("local", "technicien")
    u = st.session_state.get("utilisateur")
    if u is None:
        with st.form("connexion"):
            cle = st.text_input("Clé d'accès", type="password")
            if st.form_submit_button("Se connecter", type="primary", width="stretch"):
                u = identifier(cle)
                if u is None:
                    st.error("Clé invalide")
                else:
                    st.session_state.utilisateur = u
                    st.rerun()
        return None
    st.markdown(f"**{u.nom}** · {u.role}")
    if st.button("Se déconnecter", width="stretch"):
        st.session_state.clear()
        st.rerun()
    return u


# ---------------- Barre latérale ----------------
with st.sidebar:
    st.title("🛠️ MaintiDoc")
    moi = connexion()
if moi is None:
    st.title("Assistant documentaire de maintenance")
    st.write("Connecte-toi dans la barre latérale avec ta clé d'accès.")
    st.stop()

with st.sidebar:
    from maintidoc.indexing.store import list_documents

    docs = list_documents()
    st.subheader("Documents")
    options = {"Tous les documents": None} | {d["doc_name"]: d["doc_id"] for d in docs}
    perimetre = options[st.selectbox("Chercher dans", list(options))]
    if not docs:
        st.caption("Aucun document indexé.")
    if moi.peut_decider or not settings.api_keys:
        with st.expander("Ajouter un manuel PDF"):
            fichier = st.file_uploader("PDF", type=["pdf"], label_visibility="collapsed")
            avec_images = st.checkbox("Indexer les images (CLIP + VLM)", value=True)
            if fichier and st.button("Indexer", type="primary", width="stretch"):
                from maintidoc.indexing.indexer import ingest_pdf

                settings.pdf_dir.mkdir(parents=True, exist_ok=True)
                chemin = settings.pdf_dir / Path(fichier.name).name
                chemin.write_bytes(fichier.getvalue())
                barre = st.progress(0.0, text="Démarrage…")
                try:
                    s = ingest_pdf(chemin, progress=lambda m, f: barre.progress(min(f, 1.0), text=m), with_images=avec_images)
                    st.success(f"{s['doc_name']} : {s['pages']} pages, {s['tables']} tableaux, {s['images']} images")
                except Exception:  # noqa: BLE001
                    log.exception("Indexation")
                    st.error("Échec de l'indexation. Vérifie que PostgreSQL est démarré.")
    simple = st.toggle("RAG simple", help="Une seule recherche puis la réponse, sans agent ni workflow.")
    st.caption(f"LLM `{settings.llm_model}` · VLM `{settings.vlm_model}`")
    st.caption("Aide documentaire uniquement : ne pilote aucun équipement et ne remplace pas un technicien habilité.")

onglet_chat, onglet_photo, onglet_hist, onglet_tickets = st.tabs(["Assistant", "Photo", "Historique", "Tickets"])

# ---------------- Assistant ----------------
with onglet_chat:
    messages = st.session_state.setdefault("messages", [])
    if not messages:
        st.subheader("Que cherches-tu ?")
        st.write("Exemples : « Quelle graisse pour la pompe PC-920 ? » · « Historique de PC-920 » · "
                 "« Crée un ticket pour PC-920 : elle fuit le long de l'arbre »")
    for m in messages:
        with st.chat_message(m["role"]):
            st.markdown(m["content"])
            afficher_sources(m.get("rag"))
    if question := st.chat_input("Question, historique ou demande de ticket…", max_chars=2000):
        with st.chat_message("user"):
            st.markdown(question)
        with st.chat_message("assistant"), st.spinner("Recherche et rédaction…"):
            try:
                if simple:
                    from maintidoc.workflow.graph import rag_en_dict

                    a = moteurs()[0].answer(question, doc_id=perimetre)
                    r = {"reponse": a.answer, "rag": rag_en_dict(a)}
                else:
                    tours = [(a["content"], b["content"]) for a, b in zip(messages[::2], messages[1::2])]
                    r = workflow().demander(question, moi, "web", perimetre, tours)
            except Exception:  # noqa: BLE001
                log.exception("Question")
                st.error("Service indisponible. Vérifie que PostgreSQL et Ollama sont démarrés.")
                st.stop()
        messages += [{"role": "user", "content": question}, {"role": "assistant", "content": r["reponse"], "rag": r.get("rag")}]
        st.rerun()

# ---------------- Photo ----------------
with onglet_photo:
    st.subheader("Chercher à partir d'une photo")
    gauche, droite = st.columns([2, 3], gap="large")
    with gauche:
        photo = st.file_uploader("Photo de l'équipement", type=["jpg", "jpeg", "png", "webp"])
        if photo:
            st.image(photo, width="stretch")
        precision = st.text_input("Question (facultatif)", max_chars=500, placeholder="D'où peut venir cette fuite ?")
        lancer = st.button("Analyser la photo", type="primary", disabled=photo is None)
    with droite:
        if lancer and photo:
            from maintidoc.vision.photo import PhotoInvalide, VLMIndisponible

            with st.spinner("Lecture de la photo puis recherche dans les manuels…"):
                try:
                    a = moteurs()[1].answer(photo.getvalue(), precision, doc_id=perimetre)
                    from maintidoc.workflow.graph import rag_en_dict

                    st.session_state.photo = {"a": a, "rag": rag_en_dict(a)}
                except PhotoInvalide as exc:
                    st.error(f"Photo refusée : {exc}")
                except VLMIndisponible:
                    st.error(f"Le modèle de vision ne répond pas. Lance `ollama pull {settings.vlm_model}`.")
                except Exception:  # noqa: BLE001
                    log.exception("Photo")
                    st.error("Service indisponible. Vérifie que PostgreSQL et Ollama sont démarrés.")
        if p := st.session_state.get("photo"):
            an = p["a"].analyse
            st.markdown(f"**Vu sur la photo :** {an.equipement}")
            for nom, valeurs in (("Composants", an.composants), ("Anomalies visibles", an.anomalies), ("Textes lus", an.textes_lus)):
                if valeurs:
                    st.markdown(f"{nom} : " + ", ".join(valeurs))
            st.caption("Lecture automatique, à vérifier sur place.")
            st.divider()
            st.markdown(p["a"].answer)
            afficher_sources(p["rag"])
        elif not lancer:
            st.write("L'analyse s'affichera ici, avec les pages du manuel qui correspondent.")

# ---------------- Historique ----------------
with onglet_hist:
    try:
        equipements = depot().equipements()
    except Exception:  # noqa: BLE001
        log.exception("Base")
        equipements = None
        st.error("Base de données injoignable. Lance `docker compose up -d postgres`.")
    if equipements == []:
        st.info("Aucun équipement. Pour la démonstration : `python scripts/seed_demo.py`.")
    elif equipements:
        noms = {f"{e['code']} — {e['nom']} ({e['localisation']})": e["code"] for e in equipements}
        code = noms[st.selectbox("Équipement", list(noms))]
        lignes = depot().historique(code, 50)
        st.dataframe([{"Date": l["date"], "Type": l["type"], "Description": l["description"], "Technicien": l["technicien"],
                       "Durée (h)": l["duree_h"]} for l in lignes], hide_index=True, width="stretch")

# ---------------- Tickets ----------------
with onglet_tickets:
    if equipements is not None:
        tickets = depot().tickets(demandeur=None if moi.peut_decider else moi.nom)
        attente = [t for t in tickets if t["statut"] == "en_attente"]
        st.subheader(f"{len(attente)} ticket{'s' if len(attente) > 1 else ''} en attente")
        if msg := st.session_state.pop("info_ticket", None):
            st.success(msg)
        for t in attente:
            with st.container(border=True):
                st.markdown(f"**#{t['id']} · {t['equipement']} — {t['titre']}**")
                st.caption(f"Priorité {t['priorite']} · demandé par {t['demandeur']} via {t['origine']} · {t['cree_le']:%d/%m/%Y %H:%M}")
                st.text(t["description"])
                if t["sources"]:
                    st.caption("Documentation : " + " ; ".join(t["sources"]))
                if moi.peut_decider:
                    note = st.text_input("Commentaire", key=f"note{t['id']}", max_chars=1000)
                    c1, c2, _ = st.columns([1, 1, 3])
                    choix = True if c1.button("Approuver", key=f"ok{t['id']}", type="primary") else False if c2.button("Rejeter", key=f"non{t['id']}") else None
                    if choix is not None:
                        try:
                            d = workflow().decider(t["id"], choix, moi, note)
                            st.session_state.info_ticket = f"Ticket #{d['id']} {'approuvé' if choix else 'rejeté'}."
                            st.rerun()
                        except (ErreurMetier, DroitInsuffisant) as exc:
                            st.error(str(exc))
                else:
                    st.caption("En attente de la décision d'un responsable.")
        traites = [t for t in tickets if t["statut"] != "en_attente"]
        if traites:
            st.subheader("Déjà traités")
            st.dataframe([{"N°": t["id"], "Équipement": t["equipement"], "Titre": t["titre"], "Statut": STATUTS[t["statut"]],
                           "Décidé par": t["decide_par"], "Commentaire": t["commentaire"]} for t in traites], hide_index=True, width="stretch")
