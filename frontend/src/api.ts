import { useEffect, useState } from "react";
import type { AnswerView, DocInfo, Equipment, Intervention, Me, Source, Ticket, TicketStatus } from "./types";

// La clé d'API reste dans l'onglet (sessionStorage) : elle disparaît à la fermeture.
const KEY = "maintidoc.cle";
// en développement Vite relaie /api vers FastAPI ; construite, l'interface est servie par l'API elle-même
const BASE = import.meta.env.DEV ? "/api" : "";
let apiKey = sessionStorage.getItem(KEY) ?? "";

export const getKey = () => apiKey;
export function setKey(k: string) {
  apiKey = k;
  if (k) sessionStorage.setItem(KEY, k);
  else sessionStorage.removeItem(KEY);
}

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

const MESSAGES: Record<number, string> = {
  401: "Clé d'API absente ou invalide.",
  403: "Votre rôle ne permet pas cette action.",
  429: "Trop de requêtes : patientez quelques secondes.",
  503: "Service indisponible : vérifiez que PostgreSQL et Ollama sont démarrés.",
};

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers);
  headers.set("X-API-Key", apiKey);
  if (init.body && !(init.body instanceof FormData)) headers.set("Content-Type", "application/json");
  const res = await fetch(`${BASE}${path}`, { ...init, headers });
  if (!res.ok) {
    let detail = MESSAGES[res.status] ?? res.statusText;
    try {
      const body = await res.json();
      if (typeof body.detail === "string" && res.status !== 503) detail = body.detail;
      if (Array.isArray(body.detail)) detail = "Saisie invalide : " + body.detail.map((d: { msg: string }) => d.msg).join(", ");
    } catch { /* corps non JSON */ }
    throw new ApiError(res.status, detail);
  }
  return res.json() as Promise<T>;
}

interface RagSource { n: number; document: string; doc_id: string; page: number; type: string; element: string; extrait: string }
interface Rag { prompt?: string; citees?: number[]; outils?: { tool: string; args: Record<string, unknown> }[]; sources: RagSource[] }

function normalize(raw: {
  reponse: string; intention?: string; equipement?: string | null; ticket_id?: number | null;
  rag?: Rag | null; lignes?: Intervention[]; analyse?: AnswerView["analyse"];
}, t0: number): AnswerView {
  const rag = raw.rag ?? null;
  const cited = new Set(rag?.citees ?? []);
  const sources: Source[] = (rag?.sources ?? []).map((s) => ({
    index: s.n, document_id: s.doc_id, doc_name: s.document, page: s.page, element_id: s.element,
    element_type: s.type, content: s.extrait, has_image: s.type === "image", cited: cited.has(s.n),
  }));
  return {
    text: raw.reponse ?? "", intention: raw.analyse ? "photo" : raw.intention ?? "documentation",
    equipement: raw.equipement ?? null, ticketId: raw.ticket_id ?? null, sources,
    citedCount: cited.size, trace: rag?.outils ?? [], prompt: rag?.prompt ?? null,
    analyse: raw.analyse ?? null, lignes: raw.lignes ?? [], latencyMs: Math.round(performance.now() - t0),
  };
}

const json = (b: unknown) => JSON.stringify(b);

export const api = {
  health: () => fetch(`${BASE}/sante`).then((r) => r.ok),
  me: () => request<Me>("/moi"),
  ask: async (question: string, docId: string | null) => {
    const t0 = performance.now();
    const raw = await request<Parameters<typeof normalize>[0]>("/questions", {
      method: "POST", body: json({ question, doc_id: docId || undefined, canal: "web" }),
    });
    return normalize(raw, t0);
  },
  photo: async (photo: File, question: string) => {
    const t0 = performance.now();
    const fd = new FormData();
    fd.append("photo", photo);
    fd.append("question", question);
    return normalize(await request("/photos", { method: "POST", body: fd }), t0);
  },
  equipment: () => request<Equipment[]>("/equipements"),
  history: (code: string) => request<Intervention[]>(`/equipements/${encodeURIComponent(code)}/historique?limite=20`),
  tickets: (statut?: TicketStatus) => request<Ticket[]>(`/tickets${statut ? `?statut=${statut}` : ""}`),
  decide: (id: number, approuve: boolean, commentaire: string) =>
    request<Ticket>(`/tickets/${id}/decision`, { method: "POST", body: json({ approuve, commentaire }) }),
  documents: () => request<DocInfo[]>("/documents"),
  upload: (file: File) => {
    const fd = new FormData();
    fd.append("fichier", file);
    return request<Record<string, number | string>>("/documents", { method: "POST", body: fd });
  },
};

/** Les pages protégées exigent l'en-tête X-API-Key : on les charge en blob. */
export function useAuthedImage(path: string | null) {
  const [url, setUrl] = useState<string | null>(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    if (!path) return;
    let stop = false;
    let objectUrl: string | null = null;
    setUrl(null);
    setFailed(false);
    fetch(`${BASE}${path}`, { headers: { "X-API-Key": apiKey } })
      .then((r) => (r.ok ? r.blob() : Promise.reject(r.status)))
      .then((b) => { if (!stop) { objectUrl = URL.createObjectURL(b); setUrl(objectUrl); } })
      .catch(() => !stop && setFailed(true));
    return () => { stop = true; if (objectUrl) URL.revokeObjectURL(objectUrl); };
  }, [path]);
  return { url, failed };
}
