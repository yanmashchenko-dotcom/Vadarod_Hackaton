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
  source: string;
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

export type PaymentStatus = 'draft' | 'awaiting_otp' | 'pending_confirmation' | 'executed' | 'cancelled' | 'failed';

export interface PaymentRisk {
  horizon_days: number;
  planned_outflows: number;
  tax_due: number;
  tax_reserved: number;
  safe_amount: number;
  shortfall: number;
  can_pay_now: number;
  partial_available?: boolean;
  remaining: number;
  deferred_date?: string | null;
  explanation: string;
}

export interface DecisionReceipt {
  payment_id: number;
  transaction_id: number;
  transaction_ids?: number[];
  amount: number;
  counterparty: string;
  purpose: string;
  request: string;
  steps: string[];
  reason: string;
  executed_at: string;
}

export interface TaxReserveSuggestion {
  transaction_id: number;
  date: string;
  counterparty: string;
  income: number;
  amount: number;
  rate_percent: string;
}

export interface Invoice {
  id: number;
  number: string;
  amount: number;
  purpose: string;
  counterparty: Counterparty;
}

export interface CounterpartyCheck {
  status: 'high' | 'unknown' | 'none_found';
  warning: string;
  source: string;
}

export interface Payment {
  id: number;
  status: PaymentStatus;
  amount: number;
  purpose: string;
  tax_period: string | null;
  counterparty: Counterparty;
  account_id: number;
  balance_now: number;
  balance_before?: number | null;
  balance_after: number;
  created_at: string;
  decided_at: string | null;
  failure_reason: string | null;
  transaction_id: number | null;
  risk?: PaymentRisk | null;
  deferred_amount?: number;
  deferred_date?: string | null;
  receipt?: DecisionReceipt | null;
  invoices?: Invoice[];
  salary_items?: Array<{ counterparty: Counterparty; amount: number }>;
  counterparty_checks?: CounterpartyCheck[];
}

export interface PaymentWithToken extends Payment {
  confirm_token: string;
}

/** EAV-документ по спецификации хакатона: Черновик → Принят банком → Исполнен/Отклонен. */
export interface BankDocument {
  id: number;
  client_id: number;
  docType: string;
  status: 'Черновик' | 'Принят банком' | 'Исполнен' | 'Отклонен';
  number: string;
  attributes: Record<string, string>;
  payment_id: number | null;
  created_at: string;
  updated_at: string;
}

/** Ответ на запрос кода: в нём нет самого кода — только маскированные получатели. */
export interface OtpSent {
  payment_id: number;
  status: string;
  channels: string[];
  recipients: string[];
  expires_in_seconds: number;
}

export interface ForecastOut {
  balance: number;
  horizon_days: number;
  as_of: string;
  planned_outflows: Array<{ title: string; date: string; amount: number; source: string; kind: 'fact' | 'assumption' }>;
  planned_total: number;
  tax_due: number;
  expected_inflow: number;
  expected_inflows?: Array<{ date: string; amount: number }>;
  projected_balance: number;
  verdict: string;
  facts: string[];
  assumptions: string[];
  gaps: string[];
  formula: string;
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
  owner_client_id: number;
  currency: string;
  disclaimer: string;
  otp_channels: string[];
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

export interface ChatAttachment {
  filename: string;
  title: string;
  mime_type: string;
  base64: string;
}

export type AgentEvent =
  | { type: 'run_started'; run_id: string; conversation_id: string }
  | { type: 'text_delta'; text: string }
  | { type: 'file_ready'; file: ChatAttachment }
  | ({ type: 'tool_call' } & StepEvent)
  | ({ type: 'tool_result'; ok: boolean; summary: string; output: unknown; duration_ms: number } & StepEvent)
  | { type: 'confirmation_required'; payment: PaymentWithToken; document?: BankDocument }
  | { type: 'draft_updated'; document: BankDocument; payment?: PaymentWithToken }
  | { type: 'data_changed'; scope: string }
  | { type: 'error'; message: string; retryable: boolean }
  | { type: 'done'; text: string; conversation_id: string; steps: unknown[] };

export interface ChatRequest {
  conversation_id?: string | null;
  message?: string;
  event?: { type: 'payment_confirmed' | 'payment_cancelled'; payment_id: number };
}
