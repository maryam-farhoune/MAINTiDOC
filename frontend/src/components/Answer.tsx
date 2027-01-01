import { AlertTriangle, ClipboardCheck, Eye, History, PanelRightOpen } from "lucide-react";
import { Fragment, type ReactNode } from "react";
import type { AnswerView } from "../types";

const LABEL: Record<string, string> = {
  documentation: "Réponse documentaire",
  historique: "Historique de l'équipement",
  ticket: "Ticket proposé",
  photo: "Analyse de la photo",
  fin: "Précision nécessaire",
};

const fmtDate = (iso: string) =>
  new Date(iso).toLocaleDateString("fr-FR", { day: "numeric", month: "short", year: "numeric" });

interface Props {
  answer: AnswerView;
  active: { answer: AnswerView; index: number } | null;
  onCite: (index: number) => void;
  onOpenEvidence: () => void;
  onOpenTickets: () => void;
}

/** [S3] -> étiquette cliquable « S3 p. 6 » ; **gras** -> <strong>. */
function renderText(text: string, a: AnswerView, activeIndex: number | null, onCite: (i: number) => void) {
  const out: ReactNode[] = [];
  text.split(/(\[S\d+\])/g).forEach((part, i) => {
    const m = part.match(/^\[S(\d+)\]$/);
    const src = m ? a.sources.find((s) => s.index === Number(m[1])) : undefined;
    if (m && src) {
      out.push(
        <button key={i} type="button" className="cite" aria-pressed={activeIndex === src.index}
                title={`${src.doc_name}, page ${src.page}`} onClick={() => onCite(src.index)}>
          S{src.index} <small>p. {src.page}</small>
        </button>,
      );
      return;
    }
    part.split(/(\*\*[^*]+\*\*)/g).forEach((seg, j) => {
      if (seg.startsWith("**") && seg.endsWith("**")) out.push(<strong key={`${i}-${j}`}>{seg.slice(2, -2)}</strong>);
      else if (seg) out.push(<Fragment key={`${i}-${j}`}>{seg}</Fragment>);
    });
  });
  return out;
}

export function Answer({ answer, active, onCite, onOpenEvidence, onOpenTickets }: Props) {
  const activeIndex = active?.answer === answer ? active.index : null;
  const a = answer.analyse;
  const isDoc = answer.intention === "documentation" || answer.intention === "photo";
  const status = answer.intention === "fin" ? "needs_clarification"
    : isDoc && answer.sources.length === 0 ? "not_found" : "answered";
  const uncited = isDoc && answer.sources.length > 0 && answer.citedCount === 0;
  // l'historique est affiché en frise : on n'affiche pas aussi sa version texte
  const text = answer.intention === "historique" && answer.lignes.length ? answer.text.split("\n")[0] : answer.text;

  return (
    <article className="a" data-status={status}>
      <div className="a-mark" aria-hidden><span /></div>
      <div className="a-body">
        <p className="a-status">
          <span>{LABEL[answer.intention] ?? "Réponse"}</span>
          {answer.equipement && <span>{answer.equipement}</span>}
          {answer.sources.length > 0 && (
            <span>{answer.citedCount} source{answer.citedCount > 1 ? "s" : ""} citée{answer.citedCount > 1 ? "s" : ""} sur {answer.sources.length}</span>
          )}
          <span>{(answer.latencyMs / 1000).toFixed(1)} s</span>
        </p>

        {a && (
          <div className="obs">
            <h4><Eye size={14} style={{ verticalAlign: -2 }} /> Ce que montre la photo</h4>
            <ul>
              {a.equipement && <li>Équipement : {a.equipement}</li>}
              {!!a.composants.length && <li>Composants : {a.composants.join(", ")}</li>}
              {!!a.anomalies.length && <li>Anomalies visibles : {a.anomalies.join(", ")}</li>}
              {!!a.textes_lus.length && <li>Texte lisible : {a.textes_lus.join(", ")}</li>}
            </ul>
          </div>
        )}

        <div className="a-text">{renderText(text, answer, activeIndex, onCite)}</div>

        {answer.lignes.length > 0 && (
          <ol className="timeline" style={{ marginTop: 14 }}>
            {answer.lignes.map((l, i) => (
              <li key={i} data-type={l.type}>
                <time dateTime={l.date}>{fmtDate(l.date)}</time>
                <span className="kind">{l.type}, {l.technicien}{l.duree_h ? `, ${l.duree_h} h` : ""}</span>
                <p>{l.description}</p>
              </li>
            ))}
          </ol>
        )}

        {uncited && (
          <ul className="uncertain">
            <li><AlertTriangle size={14} /><span>La réponse ne cite aucune source : vérifiez-la dans la documentation.</span></li>
          </ul>
        )}

        <div className="a-actions">
          {answer.sources.length > 0 && (
            <button type="button" className="btn" onClick={onOpenEvidence}>
              <PanelRightOpen size={15} /> Voir les preuves
            </button>
          )}
          {answer.ticketId != null && (
            <button type="button" className="btn primary" onClick={onOpenTickets}>
              <ClipboardCheck size={15} /> Suivre le ticket #{answer.ticketId}
            </button>
          )}
          {answer.intention === "historique" && answer.lignes.length === 0 && (
            <span className="hint"><History size={13} /> Aucune intervention enregistrée.</span>
          )}
        </div>
      </div>
    </article>
  );
}
