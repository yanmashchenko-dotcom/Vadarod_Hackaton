/** Типы ответов backend (зеркало backend/app/schemas.py и событий agent/loop.py). */

export type Direction = 'in' | 'out';

export interface Account {
  id: number;
  number: string;
  title: string;
  currency: string;
  balance: number;
  is_primary: boolean;
}

export interface Balance {
  accounts: Account[];
  primary: Account;
  total: number;
  as_of: string;
}

export interface Counterparty {
  id: number;
  name: string;
  unp: string;
  iban: string;
  bank_name: string;
  kind: string;
}

export interface Transaction {
  id: number;
  account_id: number;
  booked_at: string;
  direction: Direction;
  amount: number;
  counterparty_id: number | null;
  counterparty_name: string;
  purpose: string;
  category: string | null;
  category_title: string;
  category_source: 'rule' | 'user_rule' | 'user' | 'llm' | 'none';
  category_reason: string;
  category_confidence: number;
  needs_review: boolean;
  tax_effect: number;
  tax_period: string | null;
}

export interface TransactionPage {
  items: Transaction[];
  total: number;
}

export interface Category {
  id: string;
  title: string;
  direction: 'in' | 'out' | 'any';
  tax_effect: number;
  base_note: string;
}

export type PaymentStatus = 'pending_confirmation' | 'executed' | 'cancelled' | 'failed';

export interface Payment {
  id: number;
  status: PaymentStatus;
  amount: number;
  purpose: string;
  tax_period: string | null;
  counterparty: Counterparty;
  account_id: number;
  balance_now: number;
  balance_after: number;
  created_at: string;
  decided_at: string | null;
  failure_reason: string | null;
  transaction_id: number | null;
}

export interface PaymentWithToken extends Payment {
  confirm_token: string;
}

export interface TaxStep {
  label: string;
  value: string;
  detail: string;
}

export interface TaxSummary {
  period_key: string;
  period_label: string;
  regime: string;
  rate_percent: string;
  revenue: number;
  refunds: number;
  base: number;
  tax: number;
  paid: number;
  due: number;
  payment_deadline: string;
  declaration_deadline: string;
  period_closed: boolean;
  status: 'paid' | 'due' | 'overdue' | 'in_progress' | 'nothing_due';
  excluded_income: number;
  review_count: number;
  formula: string;
  steps: TaxStep[];
  warnings: string[];
  disclaimer: string;
}

export interface LedgerOut {
  period_key: string;
  period_label: string;
  income_total: number;
  expense_total: number;
  base_income: number;
  excluded_income: number;
  review_count: number;
}

export interface AuditEvent {
  id: number;
  ts: string;
  actor: 'user' | 'agent' | 'system';
  action: string;
  entity: string | null;
  entity_id: number | null;
  summary: string;
  details: Record<string, unknown>;
  conversation_id: string | null;
}

export interface Meta {
  owner_name: string;
  currency: string;
  disclaimer: string;
  tax: { regime: string; regime_title: string; rate_percent: string; period: string };
  llm_configured: boolean;
}

// ---- События агента (NDJSON) ----

export interface StepEvent {
  id: string;
  name: string;
  title: string;
  icon: string;
  input: Record<string, unknown>;
}

export type AgentEvent =
  | { type: 'run_started'; run_id: string; conversation_id: string }
  | { type: 'text_delta'; text: string }
  | ({ type: 'tool_call' } & StepEvent)
  | ({ type: 'tool_result'; ok: boolean; summary: string; output: unknown; duration_ms: number } & StepEvent)
  | { type: 'confirmation_required'; payment: PaymentWithToken }
  | { type: 'data_changed'; scope: string }
  | { type: 'error'; message: string; retryable: boolean }
  | { type: 'done'; text: string; conversation_id: string; steps: unknown[] };

export interface ChatRequest {
  conversation_id?: string | null;
  message?: string;
  event?: { type: 'payment_confirmed' | 'payment_cancelled'; payment_id: number };
}
