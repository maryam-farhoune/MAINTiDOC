import { AlertOctagon, CheckCircle2, ClipboardPlus, PencilLine } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../api";
import type { Equipment as Eq, Intervention, Priority, Ticket, TicketDraft, TicketSeed, User } from "../types";
import { HoldButton } from "./HoldButton";

const STATUS_LAMP: Record<string, string> = {
  "en service": "on", surveillance: "warn", "à l'arrêt": "off",
};
const PRIORITIES: Priority[] = ["basse", "normale", "haute", "critique"];

const fmtDate = (iso: string) =>
  new Date(iso).toLocaleDateString("fr-FR", { day: "numeric", month: "short", year: "numeric" });

function TicketPanel({ equipment, user, seed, onCreated }: {
  equipment: Eq; user: User; seed: TicketSeed | null; onCreated: (t: Ticket, dup: boolean) => void;
}) {
  const [title, setTitle] = useState(seed?.title ?? "");
  const [description, setDescription] = useState(seed?.description ?? "");
  const [priority, setPriority] = useState<Priority>("normale");
  const [draft, setDraft] = useState<TicketDraft | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [sending, setSending] = useState(false);
  const [created, setCreated] = useState<{ t: Ticket; dup: boolean } | null>(null);
  const approvalRef = useRef<HTMLElement>(null);
  useEffect(() => {
    if (draft) approvalRef.current?.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }, [draft]);

  useEffect(() => {
    setTitle(seed?.title ?? ""); setDescription(seed?.description ?? "");
    setDraft(null); setCreated(null); setError(null);
  }, [seed, equipment.id]);

  // Toute modification invalide l'approbation : il faut revalider le contenu exact.
  const edit = <T,>(set: (v: T) => void) => (v: T) => { set(v); setDraft(null); setCreated(null); };

  const prepare = async () => {
    setError(null);
    try {
      setDraft(await api.draftTicket({ equipment_id: equipment.id, title, description, priority }));
    } catch (e) { setError((e as Error).message); }
  };

  const approve = async () => {
    if (!draft) return;
    setSending(true); setError(null);
    try {
      const r = await api.createTicket(draft);
      setCreated({ t: r.ticket, dup: r.duplicate });
      setDraft(null);
      setTitle(""); setDescription(""); setPriority("normale");
      onCreated(r.ticket, r.duplicate);
    } catch (e) { setError((e as Error).message); }
    finally { setSending(false); }
  };

  if (!user.can_create_ticket) {
    return <p className="hint">Le profil « {user.role} » consulte l'historique mais ne peut pas créer de ticket.</p>;
  }

  return (
    <div className="form">
      {created && (
        <div className="done" role="status">
          <CheckCircle2 size={18} />
          <div>
            <strong>{created.dup ? `Ticket #${created.t.id} déjà existant` : `Ticket #${created.t.id} créé`}</strong>
            <div className="hint">{created.dup
              ? "Ce contenu avait déjà été approuvé : aucun doublon n'a été créé."
              : `Approuvé par ${user.name}, ${equipment.id}, priorité ${created.t.priority}.`}</div>
          </div>
        </div>
      )}

      {!draft && (
        <>
          <label className="field"><span>Titre</span>
            <input value={title} onChange={(e) => edit(setTitle)(e.target.value)} maxLength={200} placeholder="Ex. Contrôler les vibrations côté accouplement" />
          </label>
          <label className="field"><span>Description</span>
            <textarea value={description} onChange={(e) => edit(setDescription)(e.target.value)} maxLength={4000}
                      placeholder="Constat, valeurs relevées, références documentaires…" />
          </label>
          <div className="field-row">
            <label className="field"><span>Priorité</span>
              <select value={priority} onChange={(e) => edit(setPriority)(e.target.value as Priority)}>
                {PRIORITIES.map((p) => <option key={p}>{p}</option>)}
              </select>
            </label>
            <div style={{ alignSelf: "end" }}>
              <button type="button" className="btn primary" disabled={title.trim().length < 3 || description.trim().length < 3}
                      onClick={prepare}><ClipboardPlus size={15} /> Préparer le brouillon</button>
            </div>
          </div>
        </>
      )}

      {draft && (
        <section className="approval" aria-label="Approbation du ticket" ref={approvalRef}>
          <h4>Approuver ce ticket ?</h4>
          <p className="who">Votre approbation porte sur ce contenu exact, au nom de {user.name}.</p>
          <dl>
            <dt>Équipement</dt><dd>{equipment.name}</dd>
            <dt>Titre</dt><dd>{draft.title}</dd>
            <dt>Priorité</dt><dd><span className="prio" data-p={draft.priority}>{draft.priority}</span></dd>
            <dt>Description</dt><dd>{draft.description}</dd>
          </dl>
          <HoldButton label="Maintenir pour approuver et créer" onConfirm={approve} disabled={sending} />
          <div style={{ display: "flex", justifyContent: "space-between", marginTop: 10 }}>
            <button type="button" className="btn ghost" onClick={() => setDraft(null)}><PencilLine size={15} /> Modifier</button>
            <span className="hint" style={{ alignSelf: "center" }}>
              Valable jusqu'à {new Date(draft.expires_at * 1000).toLocaleTimeString("fr-FR", { hour: "2-digit", minute: "2-digit" })}
            </span>
          </div>
          <p className="fine">Toute modification annule cette approbation. Le serveur refuse un ticket dont le contenu diffère de celui approuvé.</p>
        </section>
      )}

      {error && <p className="error-line" role="alert"><AlertOctagon size={16} /> {error}</p>}
    </div>
  );
}

export function EquipmentView({ user, seed, onToast }: {
  user: User; seed: TicketSeed | null; onToast: (m: string) => void;
}) {
  const [list, setList] = useState<Eq[]>([]);
  const [selected, setSelected] = useState<string | null>(seed?.equipment_id ?? null);
  const [history, setHistory] = useState<Intervention[]>([]);
  const [tickets, setTickets] = useState<Ticket[]>([]);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(() => {
    api.equipment().then((l) => { setList(l); setSelected((s) => s ?? l[0]?.id ?? null); })
      .catch((e) => setError(e.message));
  }, []);
  useEffect(load, [load, user.id]);
  useEffect(() => { if (seed?.equipment_id) setSelected(seed.equipment_id); }, [seed]);

  useEffect(() => {
    if (!selected) return;
    Promise.all([api.history(selected), api.tickets(selected)])
      .then(([h, t]) => { setHistory(h.interventions); setTickets(t); })
      .catch((e) => setError(e.message));
  }, [selected, user.id]);

  const eq = list.find((e) => e.id === selected);

  return (
    <div className="main">
      <header className="view-head">
        <div>
          <h2>Équipements</h2>
          <p>Historique des interventions et tickets ouverts, lus via le service de maintenance (MCP). Données de démonstration fictives.</p>
        </div>
      </header>
      <div className="content">
        {error && <p className="error-line" role="alert"><AlertOctagon size={16} /> {error}</p>}
        <table className="eq-table">
          <thead>
            <tr><th style={{ paddingLeft: 12 }}>Repère</th><th>Équipement</th><th>Emplacement</th><th>État</th><th>Tickets ouverts</th></tr>
          </thead>
          <tbody>
            {list.map((e) => (
              <tr key={e.id} className="selectable" aria-selected={e.id === selected} tabIndex={0}
                  onClick={() => setSelected(e.id)} onKeyDown={(k) => k.key === "Enter" && setSelected(e.id)}>
                <td className="eq-id">{e.id}</td>
                <td>{e.name}</td>
                <td>{e.location}</td>
                <td><span className="status-cell"><span className={`lamp ${STATUS_LAMP[e.status] ?? ""}`} />{e.status}</span></td>
                <td><span className={`count-pill${e.open_tickets ? " hot" : ""}`}>{e.open_tickets}</span></td>
              </tr>
            ))}
          </tbody>
        </table>

        {eq && (
          <div className="split">
            <section>
              <h3 className="section-title">Interventions sur {eq.id}</h3>
              {history.length === 0 ? <p className="hint">Aucune intervention enregistrée.</p> : (
                <ol className="timeline">
                  {history.map((h, i) => (
                    <li key={i} data-type={h.type}>
                      <time dateTime={h.date}>{fmtDate(h.date)}</time><span className="kind">{h.type}, {h.technician}</span>
                      <p>{h.summary}</p>
                    </li>
                  ))}
                </ol>
              )}
              <h3 className="section-title">Tickets ouverts</h3>
              {tickets.length === 0 ? <p className="hint">Aucun ticket ouvert pour cet équipement.</p> : (
                <ul className="ticket-list">
                  {tickets.map((t) => (
                    <li key={t.id}>
                      <strong><span className="prio" data-p={t.priority}>{t.priority}</span>#{t.id} {t.title}</strong>
                      <span>Créé par {t.created_by}, le {fmtDate(t.created_at)}</span>
                    </li>
                  ))}
                </ul>
              )}
            </section>
            <section>
              <h3 className="section-title">Nouveau ticket</h3>
              <TicketPanel equipment={eq} user={user} seed={seed} onCreated={(t, dup) => {
                onToast(dup ? `Ticket #${t.id} déjà existant, pas de doublon` : `Ticket #${t.id} créé`);
                api.tickets(eq.id).then(setTickets);
                load();
              }} />
            </section>
          </div>
        )}
      </div>
    </div>
  );
}
