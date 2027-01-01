import { AlertOctagon, Camera, ClipboardPlus, History, SendHorizontal, Table2, X } from "lucide-react";
import { type DragEvent, type FormEvent, type KeyboardEvent, useEffect, useRef, useState } from "react";
import { api } from "../api";
import type { AnswerView, DocInfo, Turn } from "../types";
import { Answer } from "./Answer";

const SUGGESTIONS = [
  { icon: AlertOctagon, text: "Que signifient les codes d'alarme de la pompe PC-920 ?" },
  { icon: Table2, text: "Quelles sont les valeurs de réglage du compresseur CV-840 ?" },
  { icon: History, text: "Historique des interventions sur PC-920" },
  { icon: ClipboardPlus, text: "Crée un ticket pour CV-840 : fuite d'huile au carter" },
];

interface Props {
  turns: Turn[];
  setTurns: (fn: (t: Turn[]) => Turn[]) => void;
  docs: DocInfo[];
  active: { answer: AnswerView; index: number } | null;
  onCite: (a: AnswerView, index: number) => void;
  onOpenTickets: () => void;
}

export function Assistant({ turns, setTurns, docs, active, onCite, onOpenTickets }: Props) {
  const [text, setText] = useState("");
  const [photo, setPhoto] = useState<File | null>(null);
  const [photoUrl, setPhotoUrl] = useState<string | null>(null);
  const [scope, setScope] = useState<string>("");
  const [busy, setBusy] = useState<null | "photo" | "ask">(null);
  const [drag, setDrag] = useState(false);
  const fileRef = useRef<HTMLInputElement>(null);
  const threadRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLTextAreaElement>(null);

  useEffect(() => {
    threadRef.current?.scrollTo({ top: threadRef.current.scrollHeight });
  }, [turns, busy]);

  useEffect(() => {
    if (!photo) { setPhotoUrl(null); return; }
    const u = URL.createObjectURL(photo);
    setPhotoUrl(u);
    return () => URL.revokeObjectURL(u);
  }, [photo]);

  const pickPhoto = (f: File | undefined | null) => {
    if (f && /^image\/(jpeg|png|webp)$/.test(f.type)) setPhoto(f);
  };

  const submit = async (question = text) => {
    const q = question.trim();
    if ((!q && !photo) || busy) return;
    const sentPhoto = photo;
    setTurns((t) => [...t, { role: "user", text: q || "Analyse de la photo", photoUrl: sentPhoto ? URL.createObjectURL(sentPhoto) : undefined }]);
    setText("");
    setPhoto(null);
    setBusy(sentPhoto ? "photo" : "ask");
    try {
      if (!sentPhoto && q.length < 3) throw new Error("Question trop courte (3 caractères minimum).");
      const answer = sentPhoto ? await api.photo(sentPhoto, q) : await api.ask(q, scope || null);
      setTurns((t) => [...t, { role: "assistant", answer, question: q }]);
      const first = answer.sources.find((x) => x.cited)?.index ?? answer.sources[0]?.index;
      if (first) onCite(answer, first);
    } catch (e) {
      setTurns((t) => [...t, { role: "error", text: (e as Error).message }]);
    } finally {
      setBusy(null);
      inputRef.current?.focus();
    }
  };

  const onKey = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); submit(); }
  };
  const onDrop = (e: DragEvent) => { e.preventDefault(); setDrag(false); pickPhoto(e.dataTransfer.files[0]); };

  return (
    <div className="main">
      <header className="view-head">
        <div>
          <h2>Assistant</h2>
          <p>Questions techniques, photos d'équipement, historique et tickets. Chaque affirmation renvoie à la page du manuel qui la justifie.</p>
        </div>

      </header>

      <div className="thread" ref={threadRef}>
        <div className="thread-inner">
          {turns.length === 0 && (
            <section className="welcome">
              <div className="welcome-lamp" aria-hidden>
                <span className="lamp on" /><span className="lamp warn" /><span className="lamp" />
              </div>
              <h3>Que signifie ce voyant orange ?</h3>
              <p>Posez la question, ou déposez une photo du panneau. MaintiDoc cherche dans les manuels indexés, montre la page exacte et propose un ticket qu'un responsable approuve.</p>
              <div className="prompts">
                {SUGGESTIONS.map(({ icon: Icon, text: s }) => (
                  <button key={s} type="button" onClick={() => submit(s)}><Icon size={16} />{s}</button>
                ))}
              </div>
            </section>
          )}

          {turns.map((t, i) => {
            if (t.role === "user") {
              return (
                <div className="q" key={i}>
                  {t.photoUrl && <img src={t.photoUrl} alt="Photo envoyée" />}
                  <p>{t.text}</p>
                </div>
              );
            }
            if (t.role === "error") {
              return (
                <p className="error-line" key={i} role="alert">
                  <AlertOctagon size={16} /> {t.text}
                </p>
              );
            }
            return (
              <Answer key={i} answer={t.answer} active={active}
                      onCite={(idx) => onCite(t.answer, idx)}
                      onOpenEvidence={() => onCite(t.answer, t.answer.sources.find((x) => x.cited)?.index ?? t.answer.sources[0]?.index ?? 1)}
                      onOpenTickets={onOpenTickets} />
            );
          })}

          {busy && (
            <div className="thinking" role="status">
              <div className="scan" />
              {busy === "photo"
                ? "Analyse de la photo puis recherche dans les manuels…"
                : "Le workflow cherche dans les manuels et l'historique…"}
            </div>
          )}
        </div>
      </div>

      <div className="composer-wrap">
        <form className={`composer${drag ? " drag" : ""}`}
              onSubmit={(e: FormEvent) => { e.preventDefault(); submit(); }}
              onDragOver={(e) => { e.preventDefault(); setDrag(true); }}
              onDragLeave={() => setDrag(false)} onDrop={onDrop}>
          <label className="sr-only" htmlFor="question">Votre question</label>
          <textarea id="question" ref={inputRef} rows={2} value={text} onChange={(e) => setText(e.target.value)}
                    onKeyDown={onKey} onPaste={(e) => pickPhoto(e.clipboardData.files[0])}
                    placeholder={photo ? "Que voulez-vous savoir sur cette photo ?" : "Posez une question technique ou déposez une photo…"} />
          <div className="composer-bar">
            <input ref={fileRef} type="file" accept="image/jpeg,image/png,image/webp" hidden
                   onChange={(e) => { pickPhoto(e.target.files?.[0]); e.target.value = ""; }} />
            <button type="button" className="icon-btn" onClick={() => fileRef.current?.click()} aria-label="Joindre une photo" title="Joindre une photo">
              <Camera size={18} />
            </button>
            {photo && photoUrl && (
              <span className="attach-chip">
                <img src={photoUrl} alt="" />
                {photo.name.slice(0, 18)}
                <button type="button" onClick={() => setPhoto(null)} aria-label="Retirer la photo"><X size={13} /></button>
              </span>
            )}
            <span className="grow" />
            <label className="sr-only" htmlFor="scope">Documents interrogés</label>
            <select id="scope" value={scope} onChange={(e) => setScope(e.target.value)}>
              <option value="">Tous les documents</option>
              {docs.map((d) => <option key={d.doc_id} value={d.doc_id}>{d.doc_name}</option>)}
            </select>
            <button type="submit" className="send" disabled={!!busy || (!text.trim() && !photo)} aria-label="Envoyer">
              <SendHorizontal size={18} color="#fff" />
            </button>
          </div>
        </form>
        <p className="composer-note">Aide documentaire : MaintiDoc ne pilote aucun équipement et ne remplace pas un technicien habilité.</p>
      </div>
    </div>
  );
}
