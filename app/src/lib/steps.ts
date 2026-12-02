/** Чистые функции состояния чата: применение событий агента к сообщению, разбор объяснения. */
import type { AgentEvent, BankDocument, ChatAttachment, DecisionReceipt, PaymentWithToken } from '../api/types';

export const EXPLAIN_MARKER = 'Что я сделал и почему:';

export type StepStatus = 'running' | 'ok' | 'error';

export interface AgentStep {
  id: string;
  name: string;
  title: string;
  icon: string;
  input: Record<string, unknown>;
  status: StepStatus;
  summary?: string;
  output?: unknown;
  durationMs?: number;
}

export interface AssistantMessage {
  id: string;
  role: 'assistant';
  text: string;
  steps: AgentStep[];
  status: 'streaming' | 'done' | 'error';
  error?: { message: string; retryable: boolean };
  paymentId?: number;
  receipt?: DecisionReceipt;
  attachment?: ChatAttachment;
}

export interface UserMessage {
  id: string;
  role: 'user';
  text: string;
}

export type ChatMessage = AssistantMessage | UserMessage;

export interface ApplyResult {
  message: AssistantMessage;
  conversationId?: string;
  confirmation?: PaymentWithToken;
  document?: BankDocument;
  dataChanged?: boolean;
}

export function applyEvent(msg: AssistantMessage, ev: AgentEvent): ApplyResult {
  switch (ev.type) {
    case 'run_started':
      return { message: msg, conversationId: ev.conversation_id };
    case 'text_delta':
      return { message: { ...msg, text: msg.text + ev.text } };
    case 'tool_call': {
      const step: AgentStep = { id: ev.id, name: ev.name, title: ev.title, icon: ev.icon, input: ev.input, status: 'running' };
      const text = msg.text && !msg.text.endsWith('\n') ? `${msg.text}\n\n` : msg.text;
      return { message: { ...msg, text, steps: [...msg.steps, step] } };
    }
    case 'tool_result':
      return {
        message: {
          ...msg,
          steps: msg.steps.map((s) =>
            s.id === ev.id
              ? { ...s, status: ev.ok ? 'ok' : 'error', summary: ev.summary, output: ev.output, durationMs: ev.duration_ms }
              : s,
          ),
        },
      };
    case 'confirmation_required':
      return { message: { ...msg, paymentId: ev.payment.id }, confirmation: ev.payment, document: ev.document, dataChanged: true };
    case 'draft_updated':
      return { message: msg, document: ev.document, confirmation: ev.payment, dataChanged: true };
    case 'file_ready':
      return { message: { ...msg, attachment: ev.file } };
    case 'data_changed':
      return { message: msg, dataChanged: true };
    case 'error':
      return { message: { ...msg, status: 'error', error: { message: ev.message, retryable: ev.retryable } } };
    case 'done':
      return { message: { ...msg, text: ev.text || msg.text, status: msg.status === 'error' ? 'error' : 'done' }, conversationId: ev.conversation_id, dataChanged: msg.steps.length > 0 };
    default:
      return { message: msg };
  }
}

/** Делит ответ на основную часть и блок «Что я сделал и почему» (список пунктов). */
export function splitExplanation(text: string): { answer: string; explanation: string[] } {
  const idx = text.indexOf(EXPLAIN_MARKER);
  if (idx === -1) return { answer: text.trim(), explanation: [] };
  const answer = text.slice(0, idx).trim();
  const explanation = text
    .slice(idx + EXPLAIN_MARKER.length)
    .split('\n')
    .map((l) => l.replace(/^\s*(?:[•\-*]|\d+[.)])\s*/, '').trim())
    .filter(Boolean);
  if (!answer) return { answer: explanation.join('\n'), explanation: [] };
  return { answer, explanation };
}

/** Текущий «активный» шаг для индикатора: последний выполняющийся. */
export function currentStep(msg: AssistantMessage): AgentStep | undefined {
  return [...msg.steps].reverse().find((s) => s.status === 'running');
}
