"""Interface Streamlit MaintiDoc — Étape 1 : RAG multimodal agentique.

Lancer :  streamlit run app.py
"""
from __future__ import annotations

import logging
from pathlib import Path

import streamlit as st

from maintidoc.config import settings

logging.basicConfig(level=logging.INFO)
st.set_page_config(page_title="MaintiDoc — RAG multimodal", page_icon="🛠️", layout="wide")


@st.cache_resource(show_spinner="Chargement des modèles…")
def get_engines():
    from maintidoc.agent.agent import MaintiDocAgent
    from maintidoc.rag.pipeline import RAGPipeline
    from maintidoc.rag.retriever import MultimodalRetriever

    retriever = MultimodalRetriever()
    return RAGPipeline(retriever), MaintiDocAgent(retriever)


def render_sources(ans) -> None:
    if not ans.sources:
        return
    with st.expander(f"📚 Sources ({len(ans.sources)}) — citées : "
                     f"{', '.join(f'S{i}' for i in ans.cited) or 'aucune'}"):
        for i, h in enumerate(ans.sources, start=1):
            badge = {"text": "📝", "table": "📊", "image": "🖼️"}.get(h.element_type, "•")
            mark = "✅" if i in ans.cited else "▫️"
            st.markdown(f"{mark} **[S{i}]** {badge} `{h.element_type}` — {h.doc_name}, "
                        f"**page {h.page}** · `{h.element_id}` · via {'+'.join(h.retrievers)}")
            if h.image_path and Path(h.image_path).exists():
                st.image(h.image_path, width=320)
            if h.element_type == "table":
                st.markdown(h.content)
            else:
                st.caption(h.content[:600] + ("…" if len(h.content) > 600 else ""))
    if ans.trace:
        with st.expander("🧭 Raisonnement de l'agent (outils appelés)"):
            for t in ans.trace:
                st.code(f"{t['tool']}({t['args']})", language="python")


# ---------------- Barre latérale : chargement / indexation ----------------
with st.sidebar:
    st.header("📄 Documents")
    uploaded = st.file_uploader("Charger un PDF (texte, images, tableaux)", type=["pdf"])
    with_images = st.checkbox("Indexer les images (CLIP + description VLM)", value=True)
    if uploaded and st.button("Indexer le PDF", type="primary", use_container_width=True):
        from maintidoc.indexing.indexer import ingest_pdf

        settings.pdf_dir.mkdir(parents=True, exist_ok=True)
        path = settings.pdf_dir / uploaded.name
        path.write_bytes(uploaded.getvalue())
        bar = st.progress(0.0, text="Démarrage…")
        try:
            stats = ingest_pdf(path, progress=lambda m, f: bar.progress(min(f, 1.0), text=m),
                               with_images=with_images)
            st.success(f"{stats['doc_name']} indexé : {stats['pages']} pages, "
                       f"{stats['tables']} tableaux, {stats['images']} images "
                       f"→ {stats['text_nodes']} nœuds")
        except Exception as exc:  # noqa: BLE001
            st.error(f"Échec de l'indexation : {exc}")

    from maintidoc.indexing.store import list_documents

    docs = list_documents()
    st.subheader("Index PGVector")
    if not docs:
        st.info("Aucun document indexé.")
    for d in docs:
        st.markdown(f"**{d['doc_name']}**  \n📝 {d.get('text', 0)} · 📊 {d.get('table', 0)} · "
                    f"🖼️ {d.get('image', 0)}")
    options = {"Tous les documents": None} | {d["doc_name"]: d["doc_id"] for d in docs}
    scope = options[st.selectbox("Périmètre de recherche", list(options))]

    st.divider()
    mode = st.radio("Mode", ["🤖 Agent (LangChain)", "⚡ RAG simple"],
                    help="L'agent choisit lui-même ses outils de recherche ; le RAG simple "
                         "fait une recherche hybride puis génère.")
    st.caption(f"LLM : `{settings.llm_model}` · Embeddings : `{settings.embed_model}` · "
               f"CLIP : `{settings.clip_model}`")
    if st.button("🧹 Effacer la conversation", use_container_width=True):
        st.session_state.messages = []

# ---------------- Zone principale : chat ----------------
st.title("🛠️ MaintiDoc — Assistant documentaire")
st.caption("Étape 1 · RAG multimodal agentique — LlamaIndex · PGVector · CLIP · Qwen/Ollama · LangChain. "
           "Aide documentaire uniquement : ne pilote aucun équipement.")

st.session_state.setdefault("messages", [])
for msg in st.session_state.messages:
    with st.chat_message(msg["role"]):
        st.markdown(msg["content"])
        if msg.get("answer") is not None:
            render_sources(msg["answer"])

if question := st.chat_input("Pose une question sur le document…"):
    st.session_state.messages.append({"role": "user", "content": question})
    with st.chat_message("user"):
        st.markdown(question)
    with st.chat_message("assistant"):
        with st.spinner("Recherche et génération…"):
            try:
                rag, agent = get_engines()
                if mode.startswith("🤖"):
                    history = [(a["content"], b["content"]) for a, b in
                               zip(st.session_state.messages[:-1:2], st.session_state.messages[1:-1:2])]
                    ans = agent.run(question, history=history, doc_id=scope)
                else:
                    ans = rag.answer(question, doc_id=scope)
            except Exception as exc:  # noqa: BLE001
                st.error(f"Erreur : {exc}. Vérifie que PostgreSQL et Ollama sont démarrés.")
                st.stop()
        st.markdown(ans.answer)
        render_sources(ans)
    st.session_state.messages.append({"role": "assistant", "content": ans.answer, "answer": ans})
