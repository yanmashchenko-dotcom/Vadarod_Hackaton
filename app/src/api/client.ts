/** Типизированный клиент REST API backend. Секретов в клиенте нет. */
import { API_URL, assertApiConfigured } from './config';
import type {
  AuditEvent, Balance, Category, LedgerOut, Meta, Payment, TaxSummary, Transaction, TransactionPage,
} from './types';

export class ApiError extends Error {
  constructor(
    message: string,
    public readonly code: string,
    public readonly status: number,
    public readonly details: Record<string, unknown> = {},
  ) {
    super(message);
    this.name = 'ApiError';
  }
}

export async function toApiError(res: Response): Promise<ApiError> {
  try {
    const body = await res.json();
    const err = body?.error;
    if (err?.message) return new ApiError(err.message, err.code ?? 'error', res.status, err.details ?? {});
  } catch {
    /* тело не JSON */
  }
  return new ApiError(`Сервер вернул ошибку ${res.status}`, 'http_error', res.status);
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  assertApiConfigured();
  let res: Response;
  try {
    res = await fetch(`${API_URL}${path}`, {
      ...init,
      headers: { 'Content-Type': 'application/json', ...(init?.headers ?? {}) },
    });
  } catch {
    throw new ApiError(
      `Нет связи с сервером ${API_URL}. Проверьте, что backend запущен и телефон в той же сети.`,
      'network_error',
      0,
    );
  }
  if (!res.ok) throw await toApiError(res);
  return (await res.json()) as T;
}

const qs = (params: Record<string, string | number | boolean | undefined | null>) => {
  const parts = Object.entries(params)
    .filter(([, v]) => v !== undefined && v !== null && v !== '')
    .map(([k, v]) => `${encodeURIComponent(k)}=${encodeURIComponent(String(v))}`);
  return parts.length ? `?${parts.join('&')}` : '';
};

export const api = {
  meta: () => request<Meta>('/api/meta'),
  balance: () => request<Balance>('/bank/account'),
  transactions: (p: { limit?: number; direction?: 'in' | 'out'; needs_review?: boolean } = {}) =>
    request<TransactionPage>(`/bank/transactions${qs({ limit: p.limit ?? 100, ...p })}`),
  categories: () => request<Category[]>('/bank/categories'),
  setCategory: (id: number, body: { category: string; remember: boolean; remember_by?: 'counterparty' | 'keyword'; keyword?: string }) =>
    request<{ transaction: Transaction; rule_created: boolean; reclassified_ids: number[] }>(
      `/bank/transactions/${id}/category`,
      { method: 'PATCH', body: JSON.stringify(body) },
    ),
  confirmPayment: (id: number, token: string, conversationId?: string | null) =>
    request<Payment>(`/bank/payments/${id}/confirm${qs({ conversation_id: conversationId })}`, {
      method: 'POST',
      body: JSON.stringify({ token }),
    }),
  cancelPayment: (id: number, conversationId?: string | null) =>
    request<Payment>(`/bank/payments/${id}/cancel${qs({ conversation_id: conversationId })}`, { method: 'POST' }),
  taxDue: () => request<TaxSummary>('/bank/taxes/due'),
  taxSummary: (period: string) => request<TaxSummary>(`/bank/taxes/summary${qs({ period })}`),
  ledger: (period: string) => request<LedgerOut>(`/bank/ledger${qs({ period })}`),
  audit: (limit = 200) => request<AuditEvent[]>(`/api/audit${qs({ limit })}`),
};
