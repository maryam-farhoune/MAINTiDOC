export type Status = "answered" | "needs_clarification" | "not_found";

export interface Citation {
  index: number;
  document_id: string;
  doc_name: string;
  page: number;
  element_id: string;
  element_type: string;
}

export interface Source extends Citation {
  content: string;
  score: number;
  retrievers: string[];
  has_image: boolean;
  cited: boolean;
}

export interface ToolCall {
  tool: string;
  args: Record<string, unknown>;
  preview: string;
}

export interface Observations {
  equipment?: string | null;
  visible_text?: string[];
  indicators?: string[];
  condition?: string;
  legible?: boolean;
  summary?: string;
}

export interface StructuredAnswer {
  status: Status;
  answer: string;
  citations: Citation[];
  uncertainties: string[];
  clarification_question: string | null;
  sources: Source[];
  trace: ToolCall[];
  observations: Observations | null;
  versions: Record<string, string>;
  latency_ms: number | null;
}

export interface User {
  id: string;
  name: string;
  role: "technicien" | "responsable" | "lecteur";
  can_create_ticket: boolean;
}

export interface Health {
  status: string;
  postgres: boolean;
  ollama: boolean;
  models: Record<string, string | null>;
}

export interface DocInfo {
  doc_id: string;
  doc_name: string;
  text?: number;
  table?: number;
  image?: number;
  pages?: number | null;
}

export interface Equipment {
  id: string;
  name: string;
  family: string;
  location: string;
  status: string;
  open_tickets: number;
}

export interface Intervention {
  date: string;
  type: string;
  technician: string;
  summary: string;
}

export interface Ticket {
  id: number;
  equipment_id: string;
  title: string;
  description: string;
  priority: Priority;
  status: string;
  created_by: string;
  created_at: string;
}

export type Priority = "basse" | "normale" | "haute" | "critique";

export interface TicketDraft {
  equipment_id: string;
  title: string;
  description: string;
  priority: Priority;
  requested_by: string;
  approval_token: string;
  expires_at: number;
}

export interface TicketSeed {
  equipment_id?: string;
  title: string;
  description: string;
}

export type Turn =
  | { role: "user"; text: string; photoUrl?: string }
  | { role: "assistant"; answer: StructuredAnswer; question: string }
  | { role: "error"; text: string };
