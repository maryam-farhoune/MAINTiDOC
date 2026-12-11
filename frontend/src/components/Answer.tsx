import { AlertTriangle, ClipboardPlus, Eye, HelpCircle, PanelRightOpen } from "lucide-react";
import { Fragment, type ReactNode } from "react";
import type { StructuredAnswer } from "../types";

const STATUS_LABEL: Record<StructuredAnswer["status"], string> = {
  answered: "Réponse sourcée",
  needs_clarification: "Clarification demandée",
  not_found: "Aucune source trouvée",
};

interface Props {
  answer: StructuredAnswer;
  active: { answer: StructuredAnswer; index: number } | null;
  onCite: (index: number) => void;
  onOpenEvidence: () => void;
  onTicket: () => void;
  canTicket: boolean;
}

/** Remplace [S3] par une étiquette cliquable « S3 p. 6 » et **gras** par <strong>. */
function renderText(text: string, a: StructuredAnswer, activeIndex: number | null,
                    onCite: (i: number) => void): ReactNode[] {
  const out: ReactNode[] = [];
  const parts = text.split(/(\[S\d+\](?:\s*\(p\.\s*\d+\))?)/g);
  parts.forEach((part, i) => {
    const m = part.match(/^\[S(\d+)\]/);
    if (m) {
      const idx = Number(m[1]);
      const src = a.sources.find((s) => s.index === idx);
      if (!src) {
        out.push(<Fragment key={i}>{part}</Fragment>);
        return;
      }
      out.push(
        <button key={i} type="button" className="cite" aria-pressed={activeIndex === idx}
                title={`${src.doc_name}, page ${src.page}`} onClick={() => onCite(idx)}>
          S{idx} <small>p. {src.page}</small>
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

export function Answer({ answer, active, onCite, onOpenEvidence, onTicket, canTicket }: Props) {
  const activeIndex = active?.answer === answer ? active.index : null;
  const obs = answer.observations;
  const cited = answer.citations.length;

  return (
    <article className="a" data-status={answer.status}>
      <div className="a-mark" aria-hidden><span /></div>
      <div className="a-body">
        <p className="a-status">
          <span>{STATUS_LABEL[answer.status]}</span>
          {answer.sources.length > 0 && <span>{cited} source{cited > 1 ? "s" : ""} citée{cited > 1 ? "s" : ""} sur {answer.sources.length}</span>}
          {answer.latency_ms != null && <span>{(answer.latency_ms / 1000).toFixed(1)} s</span>}
        </p>

        {obs && (
          <div className="obs">
            <h4><Eye size={14} style={{ verticalAlign: -2 }} /> Ce que montre la photo</h4>
            {obs.summary && <p style={{ margin: "0 0 4px" }}>{obs.summary}</p>}
            <ul>
              {obs.equipment && <li>Équipement : {obs.equipment}</li>}
              {!!obs.indicators?.length && <li>Voyants et affichages : {obs.indicators.join(", ")}</li>}
              {!!obs.visible_text?.length && <li>Texte lisible : {obs.visible_text.join(", ")}</li>}
              {obs.condition && <li>État visible : {obs.condition}</li>}
            </ul>
          </div>
        )}

        <div className="a-text">{renderText(answer.answer, answer, activeIndex, onCite)}</div>

        {answer.clarification_question && (
          <div className="clarify"><HelpCircle size={18} /><span>{answer.clarification_question}</span></div>
        )}

        {answer.uncertainties.length > 0 && (
          <ul className="uncertain">
            {answer.uncertainties.map((u) => (
              <li key={u}><AlertTriangle size={14} /><span>{u}</span></li>
            ))}
          </ul>
        )}

        <div className="a-actions">
          {answer.sources.length > 0 && (
            <button type="button" className="btn" onClick={onOpenEvidence}>
              <PanelRightOpen size={15} /> Voir les preuves
            </button>
          )}
          {canTicket && answer.status !== "not_found" && (
            <button type="button" className="btn ghost" onClick={onTicket}>
              <ClipboardPlus size={15} /> Préparer un ticket
            </button>
          )}
        </div>
      </div>
    </article>
  );
}
