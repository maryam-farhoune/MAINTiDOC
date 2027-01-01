import { AlertOctagon, XCircle } from "lucide-react";
import { Fragment, useCallback, useEffect, useState } from "react";
import { api } from "../api";
import type { Me, Ticket, TicketStatus } from "../types";
import { fmtDate, STATUS_LABEL, STATUS_LAMP } from "./Equipment";
import { HoldButton } from "./HoldButton";

const FILTERS: { id: TicketStatus | "tous"; label: string }[] = [
  { id: "en_attente", label: "En attente" },
  { id: "ouvert", label: "Ouverts" },
  { id: "rejete", label: "Rejetés" },
  { id: "tous", label: "Tous" },
];

function Decision({ ticket, onDone }: { ticket: Ticket; onDone: (t: Ticket) => void }) {
  const [comment, setComment] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const decide = async (ok: boolean) => {
    setBusy(true); setError(null);
    try { onDone(await api.decide(ticket.id, ok, comment.trim())); }
    catch (e) { setError((e as Error).message); setBusy(false); }
  };
  return (
    <section className="approval" aria-label={`Décision sur le ticket ${ticket.id}`}>
      <h4>Approuver le ticket #{ticket.id} ?</h4>
      <p className="who">Proposé par {ticket.demandeur} ({ticket.origine}), le {fmtDate(ticket.cree_le)}.</p>
      <dl>
        <dt>Équipement</dt><dd>{ticket.equipement}</dd>
        <dt>Titre</dt><dd>{ticket.titre}</dd>
        <dt>Priorité</dt><dd><span className="prio" data-p={ticket.priorite}>{ticket.priorite}</span></dd>
        <dt>Description</dt><dd>{ticket.description}</dd>
      </dl>
      <label className="field" style={{ marginBottom: 12 }}><span>Commentaire (facultatif)</span>
        <input value={comment} onChange={(e) => setComment(e.target.value)} maxLength={1000} />
      </label>
      <HoldButton label="Maintenir pour approuver" onConfirm={() => decide(true)} disabled={busy} />
      <div style={{ display: "flex", justifyContent: "flex-end", marginTop: 10 }}>
        <button type="button" className="btn ghost" disabled={busy} onClick={() => decide(false)}>
          <XCircle size={15} /> Rejeter
        </button>
      </div>
      {error && <p className="error-line" role="alert"><AlertOctagon size={16} /> {error}</p>}
      <p className="fine">La décision est tracée dans le journal et ne peut pas être modifiée ensuite.</p>
    </section>
  );
}

export function TicketsView({ me, onToast }: { me: Me; onToast: (m: string) => void }) {
  const [filter, setFilter] = useState<TicketStatus | "tous">("en_attente");
  const [list, setList] = useState<Ticket[]>([]);
  const [open, setOpen] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);
  const boss = me.role === "responsable";

  const load = useCallback(() => {
    api.tickets(filter === "tous" ? undefined : filter).then(setList).catch((e) => setError(e.message));
  }, [filter]);
  useEffect(load, [load]);

  return (
    <div className="main">
      <header className="view-head">
        <div>
          <h2>Tickets</h2>
          <p>{boss ? "File d'approbation : aucun ticket n'est ouvert sans votre décision."
                   : "Vos demandes et leur statut. Seul un responsable peut les approuver."}</p>
        </div>
        <div className="segmented" role="group" aria-label="Filtrer par statut">
          {FILTERS.map((f) => (
            <button key={f.id} type="button" aria-pressed={filter === f.id} onClick={() => setFilter(f.id)}>{f.label}</button>
          ))}
        </div>
      </header>
      <div className="content">
        {error && <p className="error-line" role="alert"><AlertOctagon size={16} /> {error}</p>}
        {list.length === 0 ? (
          <p className="hint">Aucun ticket dans cette liste. Proposez-en un depuis l'assistant : « Crée un ticket pour PC-920 : … ».</p>
        ) : (
          <table className="eq-table">
            <thead><tr><th style={{ paddingLeft: 12 }}>N°</th><th>Ticket</th><th>Équipement</th><th>Statut</th><th>Demandeur</th><th /></tr></thead>
            <tbody>
              {list.map((t) => (
                <Fragment key={t.id}>
                  <tr aria-selected={open === t.id}>
                    <td className="eq-id">#{t.id}</td>
                    <td><span className="prio" data-p={t.priorite}>{t.priorite}</span>{t.titre}
                      {t.commentaire && <div className="hint">« {t.commentaire} » ({t.decide_par})</div>}</td>
                    <td>{t.equipement}</td>
                    <td><span className="status-cell"><span className={`lamp ${STATUS_LAMP[t.statut]}`} />{STATUS_LABEL[t.statut]}</span></td>
                    <td>{t.demandeur}<div className="hint">{fmtDate(t.cree_le)}</div></td>
                    <td style={{ textAlign: "right" }}>
                      {boss && t.statut === "en_attente" && (
                        <button type="button" className="btn" onClick={() => setOpen(open === t.id ? null : t.id)}>
                          {open === t.id ? "Fermer" : "Décider"}
                        </button>
                      )}
                    </td>
                  </tr>
                  {open === t.id && (
                    <tr className="decision-row"><td colSpan={6} style={{ padding: "4px 0 18px" }}>
                      <Decision ticket={t} onDone={(r) => {
                        onToast(`Ticket #${r.id} ${r.statut === "ouvert" ? "approuvé" : "rejeté"}`);
                        setOpen(null); load();
                      }} />
                    </td></tr>
                  )}
                </Fragment>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </div>
  );
}
