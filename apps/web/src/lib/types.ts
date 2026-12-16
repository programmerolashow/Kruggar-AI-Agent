// Mirrors services/core/kruggar/schemas.py. Keep in step with it.

export type User = { id: string; email: string; display_name: string | null; created_at: string };

export type Conversation = { id: string; title: string | null; created_at: string; updated_at: string };

export type ToolCall = { id: string; type?: string; function: { name: string; arguments: string } };

export type Message = {
  id: string;
  seq: number;
  role: "user" | "assistant" | "tool" | "system";
  content: string | null;
  tool_calls: ToolCall[] | null;
  tool_call_id: string | null;
  task_id: string | null;
  created_at: string;
};

export type TaskStatus =
  | "queued" | "understanding" | "planning" | "awaiting_permission" | "awaiting_confirmation"
  | "executing" | "verifying" | "completed" | "failed" | "cancelled";

export type Task = {
  id: string;
  conversation_id: string;
  instruction: string;
  channel: "text" | "voice";
  status: TaskStatus;
  summary: string | null;
  error: string | null;
  created_at: string;
  updated_at: string;
  completed_at: string | null;
};

export type Step = {
  id: string;
  seq: number;
  tool_name: string;
  arguments: Record<string, unknown>;
  risk_level: number;
  status: string;
  result: Record<string, unknown> | null;
  verified: boolean | null;
  verification_detail: string | null;
  error: string | null;
  started_at: string | null;
  finished_at: string | null;
};

export type TaskDetail = Task & { steps: Step[] };

export type Confirmation = {
  id: string;
  task_id: string;
  step_id: string;
  summary: string;
  status: "pending" | "approved" | "declined" | "expired";
  requires_step_up: boolean;
  expires_at: string;
  decided_at: string | null;
};

export type Turn = { task: Task; reply: string | null; pending_confirmations: Confirmation[] };

export type Memory = { id: string; kind: string; content: string; source: string; created_at: string; updated_at: string };

export type AuditEvent = {
  id: string;
  actor: string;
  action: string;
  target_type: string | null;
  target_id: string | null;
  detail: Record<string, unknown>;
  created_at: string;
};

export const TERMINAL: TaskStatus[] = ["completed", "failed", "cancelled"];
