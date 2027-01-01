import { AlertOctagon, ClipboardPlus } from "lucide-react";
import { useEffect, useState } from "react";
import { api } from "../api";
import type { Equipment as Eq, Intervention, Ticket } from "../types";

export const fmtDate = (iso: string) =>
  new Date(iso).toLocaleDateString("fr-FR", { day: "numeric", month: "short", year: "numeric" });

export const STATUS_LABEL: Record<string, string> = { en_attente: "en attente", ouvert: "ouvert", rejete: "rejeté" };
export const STATUS_LAMP: Record<string, string> = { en_attente: "warn", ouvert: "on", rejete: "off" };

export function EquipmentView({ onToast, onOpenTickets }: { onToast: (m: string) => void; onOpenTickets: () => void }) {
  const [list, setList] = useState<Eq[]>([]);
  const [tickets, setTickets] = useState<Ticket[]>([]);
  const [selected, setSelected] = useState<string | null>(null);
  const [history, setHistory] = useState<Intervention[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [desc, setDesc] = useState("");
  const [sending, setSending] = useState(false);

  const loadTickets = () => api.tickets().then(setTickets).catch(() => setTickets([]));
  useEffect(() => {
    api.equipment().then((l) => { setList(l); setSelected((s) => s ?? l[0]?.code ?? null); })
      .catch((e) => setError(e.message));
    loadTickets();
  }, []);
  useEffect(() => {
    if (!selected) return;
    setHistory([]);
    api.history(selected).then(setHistory).catch((e) => setError(e.message));
  }, [selected]);

  const eq = list.find((e) => e.code === selected);
  const mine = tickets.filter((t) => t.equipement === selected);
  const pending = (code: string) => tickets.filter((t) => t.equipement === code && t.statut === "en_attente").length;

  const propose = async () => {
    if (!eq || desc.trim().length < 3) return;
    setSending(true); setError(null);
    try {
      const r = await api.ask(`Crée un ticket pour ${eq.code} : ${desc.trim()}`, null);
      if (r.ticketId == null) throw new Error(r.text || "Le ticket n'a pas été proposé.");
      onToast(`Ticket #${r.ticketId} proposé, en attente d'approbation`);
      setDesc("");
      loadTickets();
    } catch (e) { setError((e as Error).message); }
    finally { setSending(false); }
  };

  return (
    <div className="main">
      <header className="view-head">
        <div>
          <h2>Équipements</h2>
          <p>Parc de démonstration (données fictives) : interventions passées et tickets de chaque équipement.</p>
        </div>
      </header>
      <div className="content">
        {error && <p className="error-line" role="alert"><AlertOctagon size={16} /> {error}</p>}
        {list.length === 0 && !error && (
          <p className="hint">Aucun équipement. Lancez <code>python scripts/seed_demo.py</code> pour charger le parc de démonstration.</p>
        )}
        {list.length > 0 && (
          <table className="eq-table">
            <thead><tr><th style={{ paddingLeft: 12 }}>Code</th><th>Équipement</th><th>Localisation</th><th>Tickets en attente</th></tr></thead>
            <tbody>
              {list.map((e) => (
                <tr key={e.code} className="selectable" aria-selected={e.code === selected} tabIndex={0}
                    onClick={() => setSelected(e.code)} onKeyDown={(k) => k.key === "Enter" && setSelected(e.code)}>
                  <td className="eq-id">{e.code}</td>
                  <td>{e.nom}</td>
                  <td>{e.localisation}</td>
                  <td><span className={`count-pill${pending(e.code) ? " hot" : ""}`}>{pending(e.code)}</span></td>
                </tr>
              ))}
            </tbody>
          </table>
        )}

        {eq && (
          <div className="split">
            <section>
              <h3 className="section-title">Interventions sur {eq.code}</h3>
              {history.length === 0 ? <p className="hint">Aucune intervention enregistrée.</p> : (
                <ol className="timeline">
                  {history.map((h, i) => (
                    <li key={i} data-type={h.type === "correctif" ? "corrective" : h.type}>
                      <time dateTime={h.date}>{fmtDate(h.date)}</time>
                      <span className="kind">{h.type}, {h.technicien}{h.duree_h ? `, ${h.duree_h} h` : ""}</span>
                      <p>{h.description}</p>
                    </li>
                  ))}
                </ol>
              )}
            </section>
            <section>
              <h3 className="section-title">Tickets</h3>
              {mine.length === 0 ? <p className="hint">Aucun ticket pour cet équipement.</p> : (
                <ul className="ticket-list">
                  {mine.map((t) => (
                    <li key={t.id}>
                      <strong><span className="prio" data-p={t.priorite}>{t.priorite}</span>#{t.id} {t.titre}</strong>
                      <span className="status-cell"><span className={`lamp ${STATUS_LAMP[t.statut]}`} />{STATUS_LABEL[t.statut]}, par {t.demandeur}, le {fmtDate(t.cree_le)}</span>
                    </li>
                  ))}
                </ul>
              )}
              <h3 className="section-title">Proposer un ticket</h3>
              <div className="form">
                <label className="field"><span>Constat</span>
                  <textarea value={desc} onChange={(e) => setDesc(e.target.value)} maxLength={1500}
                            placeholder="Ex. fuite d'huile au carter, vibrations en hausse…" />
                </label>
                <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
                  <button type="button" className="btn primary" disabled={sending || desc.trim().length < 3} onClick={propose}>
                    <ClipboardPlus size={15} /> {sending ? "Proposition…" : "Proposer le ticket"}
                  </button>
                  <button type="button" className="btn ghost" onClick={onOpenTickets}>Voir la file d'approbation</button>
                </div>
                <p className="hint">Le workflow rédige le ticket ; il reste en attente jusqu'à la décision d'un responsable.</p>
              </div>
            </section>
          </div>
        )}
      </div>
    </div>
  );
}
