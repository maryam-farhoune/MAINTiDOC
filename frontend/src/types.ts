export type Role = "technicien" | "responsable";
export interface Me { nom: string; role: Role }

export interface Source {
  index: number;
  document_id: string;
  doc_name: string;
  page: number;
  element_id: string;
  element_type: string;
  content: string;
  has_image: boolean;
  cited: boolean;
}

export interface ToolCall { tool: string; args: Record<string, unknown>; preview?: string }

export interface PhotoAnalysis {
  equipement: string;
  composants: string[];
  anomalies: string[];
  textes_lus: string[];
  requete: string;
}

export interface Intervention {
  id?: number;
  date: string;
  type: string;
  description: string;
  technicien: string;
  duree_h?: number | null;
}

/** Réponse de l'API normalisée pour l'interface. */
export interface AnswerView {
  text: string;
  intention: "documentation" | "historique" | "ticket" | "fin" | "photo" | string;
  equipement: string | null;
  ticketId: number | null;
  sources: Source[];
  citedCount: number;
  trace: ToolCall[];
  prompt: string | null;
  analyse: PhotoAnalysis | null;
  lignes: Intervention[];
  latencyMs: number;
}

export interface Equipment { code: string; nom: string; localisation: string }

export type Priority = "basse" | "normale" | "haute" | "critique";
export type TicketStatus = "en_attente" | "ouvert" | "rejete";

export interface Ticket {
  id: number;
  equipement: string;
  titre: string;
  description: string;
  priorite: Priority;
  statut: TicketStatus;
  demandeur: string;
  origine: string;
  sources: unknown;
  cree_le: string;
  decide_par: string | null;
  decide_le: string | null;
  commentaire: string | null;
}

export interface DocInfo {
  doc_id: string;
  doc_name: string;
  text?: number;
  table?: number;
  image?: number;
}

export type Turn =
  | { role: "user"; text: string; photoUrl?: string }
  | { role: "assistant"; answer: AnswerView; question: string }
  | { role: "error"; text: string };
