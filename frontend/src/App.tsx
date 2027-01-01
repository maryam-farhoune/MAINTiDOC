import { CheckCircle2, KeyRound, LogOut } from "lucide-react";
import { type FormEvent, useCallback, useEffect, useState } from "react";
import { api, getKey, setKey } from "./api";
import { Assistant } from "./components/Assistant";
import { DocumentsView } from "./components/Documents";
import { EquipmentView } from "./components/Equipment";
import { Evidence } from "./components/Evidence";
import { TicketsView } from "./components/Tickets";
import type { AnswerView, DocInfo, Me, Turn } from "./types";

type View = "assistant" | "tickets" | "equipment" | "documents";

const NAV: { id: View; label: string; emoji: string }[] = [
  { id: "assistant", label: "Assistant", emoji: "💬" },
  { id: "tickets", label: "Tickets", emoji: "🎫" },
  { id: "equipment", label: "Machines", emoji: "⚙️" },
  { id: "documents", label: "Manuels", emoji: "📚" },
];

const ROLE_NOTE: Record<Me["role"], string> = {
  technicien: "Interroge, consulte et propose des tickets.",
  responsable: "Approuve les tickets et ajoute des manuels.",
};

function Login({ onLogin }: { onLogin: (me: Me) => void }) {
  const [key, setValue] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true); setError(null);
    setKey(key.trim());
    try { onLogin(await api.me()); }
    catch (err) { setKey(""); setError((err as Error).message); }
    finally { setBusy(false); }
  };
  return (
    <main className="login">
      <form className="login-card" onSubmit={submit}>
        <div className="brand">
          <div className="login-mascot" aria-hidden />
          <div><h1>maintidoc</h1><p>Assistant de maintenance</p></div>
        </div>
        <label className="field"><span>Clé d'API</span>
          <input type="password" autoComplete="off" value={key} onChange={(e) => setValue(e.target.value)}
                 placeholder="md_…" autoFocus />
        </label>
        <button type="submit" className="btn primary" disabled={busy || key.trim().length < 8}>
          <KeyRound size={15} /> {busy ? "Vérification…" : "Se connecter"}
        </button>
        {error && <p className="error-line" role="alert">{error}</p>}
        <p className="hint">Créer une clé : <code>python scripts/create_key.py amina responsable</code>, puis ajouter
          l'empreinte à <code>API_KEYS</code> dans <code>.env</code>. La clé reste dans cet onglet uniquement.</p>
      </form>
    </main>
  );
}

export default function App() {
  const [me, setMe] = useState<Me | null>(null);
  const [checking, setChecking] = useState(!!getKey());
  const [view, setView] = useState<View>("assistant");
  const [apiUp, setApiUp] = useState<boolean | null>(null);
  const [docs, setDocs] = useState<DocInfo[]>([]);
  const [turns, setTurns] = useState<Turn[]>([]);
  const [active, setActive] = useState<{ answer: AnswerView; index: number } | null>(null);
  const [evidenceOpen, setEvidenceOpen] = useState(false);
  const [toast, setToast] = useState<string | null>(null);

  useEffect(() => {
    if (getKey()) api.me().then(setMe).catch(() => setKey("")).finally(() => setChecking(false));
    const ping = () => api.health().then(setApiUp).catch(() => setApiUp(false));
    ping();
    const t = setInterval(ping, 20000);
    return () => clearInterval(t);
  }, []);
  const loadDocs = useCallback(() => { api.documents().then(setDocs).catch(() => setDocs([])); }, []);
  useEffect(() => { if (me) loadDocs(); }, [me, loadDocs]);
  useEffect(() => {
    if (!toast) return;
    const t = setTimeout(() => setToast(null), 3800);
    return () => clearTimeout(t);
  }, [toast]);

  if (checking) return null;
  if (!me) return <Login onLogin={setMe} />;

  const logout = () => { setKey(""); setMe(null); setTurns([]); setActive(null); setView("assistant"); };
  const cite = (answer: AnswerView, index: number) => { setActive({ answer, index }); setEvidenceOpen(true); };
  const showEvidence = view === "assistant" && (evidenceOpen || window.innerWidth > 1180);
  const lamp = (ok: boolean | null) => (ok == null ? "" : ok ? "on" : "off");

  return (
    <div className={`shell${showEvidence ? "" : " no-evidence"}`}>
      <nav className="panel" aria-label="Navigation principale">
        <div className="brand">
          <div className="brand-mark" aria-hidden><span /></div>
          <div><h1>maintidoc</h1><p>Assistant de maintenance</p></div>
        </div>

        <div className="nav">
          {NAV.map(({ id, label, emoji }) => (
            <button key={id} type="button" aria-current={view === id ? "page" : undefined} onClick={() => setView(id)}>
              <span className="emoji" aria-hidden>{emoji}</span><span>{label}</span>
            </button>
          ))}
        </div>

        <div className="panel-section">
          <h2>Connecté</h2>
          <p style={{ margin: 0 }}>{me.nom}, {me.role}</p>
          <p className="role-note">{ROLE_NOTE[me.role]}</p>
          <button type="button" className="btn ghost logout" onClick={logout}><LogOut size={14} /> Se déconnecter</button>
        </div>

        <div className="panel-section">
          <h2>État des services</h2>
          <ul className="lamps">
            <li><span className={`lamp ${lamp(apiUp)}`} />API<small>FastAPI</small></li>
            <li><span className={`lamp ${docs.length ? "on" : ""}`} />Index<small>{docs.length} manuel{docs.length > 1 ? "s" : ""}</small></li>
          </ul>
        </div>

        <div className="streak">
          <b>{turns.filter((t) => t.role === "assistant").length}</b>
          réponse{turns.filter((t) => t.role === "assistant").length > 1 ? "s" : ""} sourcée{turns.filter((t) => t.role === "assistant").length > 1 ? "s" : ""} cette session 🔥
        </div>

        <p className="panel-foot">Projet intégrateur EMSI, 2026-2027<br />Aide documentaire : ne pilote aucun équipement.</p>
      </nav>

      {view === "assistant" && (
        <Assistant turns={turns} setTurns={setTurns} docs={docs} active={active} onCite={cite}
                   onOpenTickets={() => setView("tickets")} />
      )}
      {view === "tickets" && <TicketsView me={me} onToast={setToast} />}
      {view === "equipment" && <EquipmentView onToast={setToast} onOpenTickets={() => setView("tickets")} />}
      {view === "documents" && <DocumentsView docs={docs} user={me} reload={loadDocs} onToast={setToast} />}

      {view === "assistant" && (
        <Evidence answer={active?.answer ?? null} index={active?.index ?? null}
                  onSelect={(i) => active && setActive({ answer: active.answer, index: i })}
                  onClose={() => setEvidenceOpen(false)} />
      )}

      {toast && <div className="toast" role="status"><CheckCircle2 size={16} /> {toast}</div>}
    </div>
  );
}
