import { AlertOctagon, FileText, FileUp, Image, Table2, Trash2 } from "lucide-react";
import { type DragEvent, useRef, useState } from "react";
import { api } from "../api";
import type { DocInfo, User } from "../types";

export function DocumentsView({ docs, user, reload, onToast }: {
  docs: DocInfo[]; user: User; reload: () => void; onToast: (m: string) => void;
}) {
  const [drag, setDrag] = useState(false);
  const [withImages, setWithImages] = useState(true);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const input = useRef<HTMLInputElement>(null);
  const canUpload = user.role !== "lecteur";

  const upload = async (file?: File | null) => {
    if (!file || busy) return;
    if (!file.name.toLowerCase().endsWith(".pdf")) { setError("Seuls les fichiers PDF sont acceptés."); return; }
    setBusy(file.name); setError(null);
    try {
      const s = await api.upload(file, withImages);
      onToast(`${s.doc_name} indexé : ${s.pages} pages, ${s.tables} tableaux, ${s.images} figures`);
      reload();
    } catch (e) { setError((e as Error).message); }
    finally { setBusy(null); }
  };

  const remove = async (d: DocInfo) => {
    if (!confirm(`Retirer « ${d.doc_name} » de l'index ? Le fichier PDF reste sur le serveur.`)) return;
    try { await api.deleteDocument(d.doc_id); onToast(`${d.doc_name} retiré de l'index`); reload(); }
    catch (e) { setError((e as Error).message); }
  };

  const onDrop = (e: DragEvent) => { e.preventDefault(); setDrag(false); if (canUpload) upload(e.dataTransfer.files[0]); };

  return (
    <div className="main">
      <header className="view-head">
        <div>
          <h2>Documents</h2>
          <p>Manuels et procédures indexés : texte, tableaux et figures sont découpés, vectorisés et conservés avec leur page d'origine.</p>
        </div>
      </header>
      <div className="content">
        {canUpload ? (
          <div className={`drop${drag ? " drag" : ""}`} onDragOver={(e) => { e.preventDefault(); setDrag(true); }}
               onDragLeave={() => setDrag(false)} onDrop={onDrop}>
            <FileUp size={30} />
            <div className="grow">
              <h3>{busy ? `Indexation de ${busy}…` : "Déposer un PDF à indexer"}</h3>
              <p>{busy ? "Extraction, embeddings et écriture dans PGVector. Comptez une à deux minutes avec les figures."
                       : "Glissez le fichier ici ou choisissez-le. 50 Mo maximum."}</p>
              {busy && <div className="scan" style={{ marginTop: 10, width: 220 }} />}
            </div>
            <label className="check">
              <input type="checkbox" checked={withImages} onChange={(e) => setWithImages(e.target.checked)} />
              Décrire les figures (VLM)
            </label>
            <input ref={input} type="file" accept="application/pdf" hidden
                   onChange={(e) => { upload(e.target.files?.[0]); e.target.value = ""; }} />
            <button type="button" className="btn primary" disabled={!!busy} onClick={() => input.current?.click()}>Choisir un PDF</button>
          </div>
        ) : <p className="hint">Le profil lecteur consulte les documents mais n'en ajoute pas.</p>}

        {error && <p className="error-line" role="alert" style={{ marginTop: 12 }}><AlertOctagon size={16} /> {error}</p>}

        <h3 className="section-title">Index</h3>
        {docs.length === 0 ? (
          <p className="hint">Aucun document indexé. Déposez un premier manuel pour commencer.</p>
        ) : (
          <table className="eq-table">
            <thead><tr><th style={{ paddingLeft: 12 }}>Document</th><th>Pages</th><th>Contenu indexé</th><th /></tr></thead>
            <tbody>
              {docs.map((d) => (
                <tr key={d.doc_id}>
                  <td style={{ paddingLeft: 12 }}><strong>{d.doc_name}</strong><div className="hint">{d.doc_id}</div></td>
                  <td>{d.pages ?? "?"}</td>
                  <td>
                    <span className="doc-row-meta">
                      <span title="Passages"><FileText size={14} /> {d.text ?? 0} passages</span>
                      <span title="Tableaux"><Table2 size={14} /> {d.table ?? 0}</span>
                      <span title="Figures"><Image size={14} /> {d.image ?? 0}</span>
                    </span>
                  </td>
                  <td style={{ textAlign: "right" }}>
                    {user.role === "responsable" && (
                      <button type="button" className="btn ghost" onClick={() => remove(d)} aria-label={`Retirer ${d.doc_name}`}>
                        <Trash2 size={15} /> Retirer
                      </button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </div>
  );
}
