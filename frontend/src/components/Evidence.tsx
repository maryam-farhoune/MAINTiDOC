import { ChevronLeft, ChevronRight, FileSearch, FileText, Image, Table2, X } from "lucide-react";
import { Fragment, useEffect, useState } from "react";
import { useAuthedImage } from "../api";
import type { Source, StructuredAnswer } from "../types";

const KIND: Record<string, { label: string; icon: typeof FileText }> = {
  text: { label: "Passage", icon: FileText },
  table: { label: "Tableau", icon: Table2 },
  image: { label: "Figure", icon: Image },
};

const TOOL_LABEL: Record<string, string> = {
  search_documents: "Recherche dans les documents",
  search_tables: "Recherche dans les tableaux",
  search_figures: "Recherche de figures",
  read_page: "Lecture d'une page",
};

/** Tableau Markdown (PyMuPDF `to_markdown`) -> <table>, titre éventuel au-dessus. */
function MarkdownTable({ md }: { md: string }) {
  const lines = md.split("\n").map((l) => l.trim());
  const rows = lines.filter((l) => l.startsWith("|") && !/^\|[\s:|-]+\|$/.test(l))
    .map((l) => l.slice(1, -1).split("|").map((c) => c.replace(/<br>/g, " ").trim()));
  const title = lines.filter((l) => l && !l.startsWith("|")).join(" ");
  if (rows.length < 2) return <pre>{md}</pre>;
  const [head, ...body] = rows;
  return (
    <div className="md-table">
      {title && <p>{title}</p>}
      <table>
        <thead><tr>{head.map((c, i) => <th key={i}>{c.startsWith("Col") ? "" : c}</th>)}</tr></thead>
        <tbody>{body.map((r, i) => <tr key={i}>{r.map((c, j) => <td key={j}>{c}</td>)}</tr>)}</tbody>
      </table>
    </div>
  );
}

function PageViewer({ source }: { source: Source }) {
  const [page, setPage] = useState(source.page);
  useEffect(() => setPage(source.page), [source]);
  const hl = page === source.page ? `?highlight=${encodeURIComponent(source.element_id)}` : "";
  const { url, failed } = useAuthedImage(`/api/documents/${source.document_id}/pages/${page}${hl}`);
  const fig = useAuthedImage(source.has_image
    ? `/api/documents/${source.document_id}/elements/${source.element_id}/image` : null);
  const kind = KIND[source.element_type] ?? KIND.text;

  return (
    <section className="page-view" aria-label={`Page ${page} de ${source.doc_name}`}>
      <div className="page-frame">
        {url && <img src={url} alt={`Page ${page} de ${source.doc_name}`} />}
        {!url && !failed && <div className="scan" aria-label="Chargement de la page" />}
        {failed && <p className="hint" style={{ padding: 24 }}>Aperçu indisponible : le PDF d'origine n'est plus sur le serveur.</p>}
        <span className="page-tag">p. {page}</span>
      </div>
      <div className="page-nav">
        <button type="button" className="btn ghost" disabled={page <= 1} onClick={() => setPage(page - 1)}>
          <ChevronLeft size={15} /> Page précédente
        </button>
        {page !== source.page && (
          <button type="button" className="btn ghost" onClick={() => setPage(source.page)}>Revenir à p. {source.page}</button>
        )}
        <button type="button" className="btn ghost" onClick={() => setPage(page + 1)}>
          Page suivante <ChevronRight size={15} />
        </button>
      </div>
      {fig.url && (
        <figure className="figure-crop" style={{ margin: "12px 0 0" }}>
          <img src={fig.url} alt={`Figure extraite, page ${source.page}`} />
        </figure>
      )}
      <div className="excerpt">
        <h4>{kind.label} retenu{kind.label === "Figure" ? "e" : ""} : {source.element_id}</h4>
        {source.element_type === "table" ? <MarkdownTable md={source.content} /> : <p>{source.content}</p>}
      </div>
    </section>
  );
}

interface Props {
  answer: StructuredAnswer | null;
  index: number | null;
  onSelect: (i: number) => void;
  onClose: () => void;
}

export function Evidence({ answer, index, onSelect, onClose }: Props) {
  const source = answer?.sources.find((s) => s.index === index) ?? answer?.sources[0] ?? null;

  if (!answer || !source) {
    return (
      <aside className="evidence" aria-label="Preuves">
        <div className="ev-empty">
          <FileSearch size={28} />
          <p>Les pages citées s'affichent ici. Cliquez sur une référence comme <b>S1 p. 8</b> dans une réponse pour ouvrir la page du document.</p>
        </div>
      </aside>
    );
  }

  return (
    <aside className="evidence" aria-label="Preuves">
      <header className="ev-head">
        <div className="grow">
          <h2>Source S{source.index}</h2>
          <p>{source.doc_name}, page {source.page}</p>
        </div>
        <button type="button" className="icon-btn close-ev" onClick={onClose} aria-label="Fermer les preuves"><X size={18} /></button>
      </header>
      <div className="ev-scroll">
        <PageViewer source={source} />

        <ul className="src-list" aria-label="Sources récupérées">
          {answer.sources.map((s) => {
            const k = KIND[s.element_type] ?? KIND.text;
            const Icon = k.icon;
            return (
              <li key={s.index}>
                <button type="button" aria-current={s.index === source.index} onClick={() => onSelect(s.index)}>
                  <span className={`src-num${s.cited ? "" : " dim"}`}>S{s.index}</span>
                  <span className="src-meta">
                    Page {s.page}{s.cited ? ", citée" : ", non citée"}
                    <span>{s.content.replace(/\s+/g, " ").slice(0, 90)}</span>
                  </span>
                  <span className="src-kind"><Icon size={13} /> {k.label}</span>
                </button>
              </li>
            );
          })}
        </ul>

        {answer.trace.length > 0 && (
          <section className="ev-block">
            <h3>Démarche de l'agent</h3>
            <ol className="trace">
              {answer.trace.map((t, i) => (
                <li key={i}>
                  <div>
                    <code>{TOOL_LABEL[t.tool] ?? t.tool}</code>
                    <span>{Object.values(t.args).map(String).join(", ")}</span>
                  </div>
                </li>
              ))}
            </ol>
          </section>
        )}

        <section className="ev-block">
          <h3>Traçabilité</h3>
          <dl className="versions">
            {Object.entries(answer.versions).map(([k, v]) => (
              <Fragment key={k}><dt>{k}</dt><dd>{v}</dd></Fragment>
            ))}
          </dl>
        </section>
      </div>
    </aside>
  );
}
