import { useEffect, useState } from "react";
import type {
  DocInfo, Equipment, Health, Intervention, Priority, StructuredAnswer, Ticket, TicketDraft, User,
} from "./types";

let currentUser = localStorage.getItem("maintidoc.user") ?? "tech.amine";

export function setApiUser(id: string) {
  currentUser = id;
  localStorage.setItem("maintidoc.user", id);
}
export const getApiUser = () => currentUser;

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers);
  headers.set("X-User-Id", currentUser);
  if (init.body && !(init.body instanceof FormData)) headers.set("Content-Type", "application/json");
  const res = await fetch(path, { ...init, headers });
  if (!res.ok) {
    let detail = res.statusText;
    try {
      const body = await res.json();
      detail = typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail);
    } catch { /* corps non JSON */ }
    throw new ApiError(res.status, detail || `Erreur ${res.status}`);
  }
  return res.json() as Promise<T>;
}

const json = (body: unknown) => JSON.stringify(body);

export const api = {
  health: () => request<Health>("/api/health"),
  users: () => request<User[]>("/api/users"),
  documents: () => request<DocInfo[]>("/api/documents"),
  upload: (file: File, withImages: boolean) => {
    const fd = new FormData();
    fd.append("file", file);
    fd.append("with_images", String(withImages));
    return request<Record<string, number | string>>("/api/documents", { method: "POST", body: fd });
  },
  deleteDocument: (id: string) => request(`/api/documents/${id}`, { method: "DELETE" }),
  ask: (question: string, mode: "agent" | "rag", docId: string | null, history: [string, string][]) =>
    request<StructuredAnswer>("/api/ask", {
      method: "POST", body: json({ question, mode, doc_id: docId, history }),
    }),
  analyze: (photo: File, question: string, docId: string | null) => {
    const fd = new FormData();
    fd.append("photo", photo);
    fd.append("question", question);
    if (docId) fd.append("doc_id", docId);
    return request<StructuredAnswer>("/api/analyze", { method: "POST", body: fd });
  },
  equipment: () => request<Equipment[]>("/api/equipment"),
  history: (id: string) =>
    request<{ equipment: Equipment; interventions: Intervention[] }>(`/api/equipment/${id}/history`),
  tickets: (id: string) => request<Ticket[]>(`/api/equipment/${id}/tickets`),
  draftTicket: (c: { equipment_id: string; title: string; description: string; priority: Priority }) =>
    request<TicketDraft>("/api/tickets/draft", { method: "POST", body: json(c) }),
  createTicket: (d: TicketDraft) =>
    request<{ ticket: Ticket; duplicate: boolean }>("/api/tickets", {
      method: "POST",
      body: json({
        equipment_id: d.equipment_id, title: d.title, description: d.description,
        priority: d.priority, approval_token: d.approval_token,
      }),
    }),
};

/** Les images protégées exigent l'en-tête X-User-Id : on les charge en blob. */
export function useAuthedImage(path: string | null) {
  const [url, setUrl] = useState<string | null>(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    if (!path) return;
    let revoked = false;
    let objectUrl: string | null = null;
    setUrl(null);
    setFailed(false);
    fetch(path, { headers: { "X-User-Id": currentUser } })
      .then((r) => (r.ok ? r.blob() : Promise.reject(r.status)))
      .then((b) => {
        if (revoked) return;
        objectUrl = URL.createObjectURL(b);
        setUrl(objectUrl);
      })
      .catch(() => !revoked && setFailed(true));
    return () => {
      revoked = true;
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [path]);
  return { url, failed };
}
