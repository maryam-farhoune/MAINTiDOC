import { CheckCircle2, Library, MessageSquareText, Wrench } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { api, getApiUser, setApiUser } from "./api";
import { Assistant } from "./components/Assistant";
import { DocumentsView } from "./components/Documents";
import { EquipmentView } from "./components/Equipment";
import { Evidence } from "./components/Evidence";
import type { DocInfo, Health, StructuredAnswer, TicketSeed, Turn, User } from "./types";

type View = "assistant" | "equipment" | "documents";

const NAV: { id: View; label: string; icon: typeof Wrench }[] = [
  { id: "assistant", label: "Assistant", icon: MessageSquareText },
  { id: "equipment", label: "Équipements", icon: Wrench },
  { id: "documents", label: "Documents", icon: Library },
];

const ROLE_NOTE: Record<User["role"], string> = {
  technicien: "Consulte, interroge et propose des tickets.",
  responsable: "Tous les droits, dont le retrait de documents.",
  lecteur: "Lecture seule : aucun ticket ni import.",
};

export default function App() {
  const [view, setView] = useState<View>("assistant");
  const [users, setUsers] = useState<User[]>([]);
  const [userId, setUserId] = useState(getApiUser());
  const [health, setHealth] = useState<Health | null>(null);
  const [healthFailed, setHealthFailed] = useState(false);
  const [docs, setDocs] = useState<DocInfo[]>([]);
  const [turns, setTurns] = useState<Turn[]>([]);
  const [active, setActive] = useState<{ answer: StructuredAnswer; index: number } | null>(null);
  const [evidenceOpen, setEvidenceOpen] = useState(false);
  const [seed, setSeed] = useState<TicketSeed | null>(null);
  const [toast, setToast] = useState<string | null>(null);

  const user = users.find((u) => u.id === userId) ?? users[0];

  const loadDocs = useCallback(() => { api.documents().then(setDocs).catch(() => setDocs([])); }, []);

  useEffect(() => {
    api.users().then(setUsers).catch(() => undefined);
    const ping = () => api.health().then((h) => { setHealth(h); setHealthFailed(false); })
      .catch(() => setHealthFailed(true));
    ping();
    const t = setInterval(ping, 20000);
    return () => clearInterval(t);
  }, []);
  useEffect(loadDocs, [loadDocs, userId]);
  useEffect(() => {
    if (!toast) return;
    const t = setTimeout(() => setToast(null), 3800);
    return () => clearTimeout(t);
  }, [toast]);

  const switchUser = (id: string) => { setApiUser(id); setUserId(id); };
  const cite = (answer: StructuredAnswer, index: number) => { setActive({ answer, index }); setEvidenceOpen(true); };
  const showEvidence = view === "assistant" && (evidenceOpen || window.innerWidth > 1180);

  const lamp = (ok: boolean | undefined) => (healthFailed ? "off" : ok == null ? "" : ok ? "on" : "off");

  return (
    <div className={`shell${showEvidence ? "" : " no-evidence"}`}>
      <nav className="panel" aria-label="Navigation principale">
        <div className="brand">
          <div className="brand-mark" aria-hidden><span /></div>
          <div>
            <h1>MaintiDoc</h1>
            <p>Assistant de maintenance</p>
          </div>
        </div>

        <div className="nav">
          {NAV.map(({ id, label, icon: Icon }) => (
            <button key={id} type="button" aria-current={view === id ? "page" : undefined} onClick={() => setView(id)}>
              <Icon size={19} /><span>{label}</span>
            </button>
          ))}
        </div>

        <div className="panel-section">
          <h2><label htmlFor="user">Connecté en tant que</label></h2>
          <select id="user" value={userId} onChange={(e) => switchUser(e.target.value)}>
            {users.map((u) => <option key={u.id} value={u.id}>{u.name}</option>)}
          </select>
          {user && <p className="role-note">{ROLE_NOTE[user.role]}</p>}
        </div>

        <div className="panel-section">
          <h2>État des services</h2>
          <ul className="lamps">
            <li><span className={`lamp ${lamp(!healthFailed && !!health)}`} />API<small>FastAPI</small></li>
            <li><span className={`lamp ${lamp(health?.postgres)}`} />Index vectoriel<small>PGVector</small></li>
            <li><span className={`lamp ${lamp(health?.ollama)}`} />Modèles<small>Ollama</small></li>
            <li><span className={`lamp ${health?.models.reranker ? "on" : ""}`} />Reranker<small>{health?.models.reranker ? "actif" : "désactivé"}</small></li>
          </ul>
        </div>

        <p className="panel-foot">
          {health ? <>LLM {health.models.llm}<br />VLM {health.models.vlm}</> : "Connexion à l'API…"}
          <br />Projet intégrateur EMSI, 2026
        </p>
      </nav>

      {view === "assistant" && (
        <Assistant turns={turns} setTurns={setTurns} docs={docs} canTicket={!!user?.can_create_ticket}
                   active={active} onCite={cite}
                   onTicket={(s) => { setSeed(s); setView("equipment"); }} />
      )}
      {view === "equipment" && user && <EquipmentView user={user} seed={seed} onToast={setToast} />}
      {view === "documents" && user && <DocumentsView docs={docs} user={user} reload={loadDocs} onToast={setToast} />}

      {view === "assistant" && (
        <Evidence answer={active?.answer ?? null} index={active?.index ?? null}
                  onSelect={(i) => active && setActive({ answer: active.answer, index: i })}
                  onClose={() => setEvidenceOpen(false)} />
      )}

      {toast && <div className="toast" role="status"><CheckCircle2 size={16} /> {toast}</div>}
    </div>
  );
}
