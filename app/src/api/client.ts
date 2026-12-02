/** Типизированный клиент REST API backend. Секретов в клиенте нет. */
import { API_URL, assertApiConfigured } from './config';
import type {
  AuditEvent, Balance, Category, ForecastOut, LedgerOut, Meta, OtpSent, Payment, PaymentWithToken, TaxReserveSuggestion, TaxSummary, Transaction,
  TransactionPage,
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

const READ_TIMEOUT_MS = 8_000;

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  assertApiConfigured();
  const controller = !init?.method || init.method === 'GET' ? new AbortController() : undefined;
  const timeout = controller ? setTimeout(() => controller.abort(), READ_TIMEOUT_MS) : undefined;
  try {
    const res = await fetch(`${API_URL}${path}`, {
      ...init,
      signal: controller?.signal ?? init?.signal,
      headers: { 'Content-Type': 'application/json', ...(init?.headers ?? {}) },
    }).catch(() => {
      throw new ApiError(
        `Нет связи с сервером ${API_URL}. Проверьте, что сервер приложения доступен.`,
        'network_error',
        0,
      );
    });
    if (!res.ok) throw await toApiError(res);
    return await res.json() as T;
  } catch (error) {
    if (controller?.signal.aborted) {
      throw new ApiError('Сервер долго отвечает. Попробуйте ещё раз.', 'request_timeout', 0);
    }
    throw error;
  } finally {
    clearTimeout(timeout);
  }
}

const qs = (params: Record<string, string | number | boolean | undefined | null>) => {
  const parts = Object.entries(params)
    .filter(([, v]) => v !== undefined && v !== null && v !== '')
    .map(([k, v]) => `${encodeURIComponent(k)}=${encodeURIComponent(String(v))}`);
  return parts.length ? `?${parts.join('&')}` : '';
};

type TransactionFilters = { direction?: 'in' | 'out'; needs_review?: boolean };

async function transactions(params: TransactionFilters & { limit?: number; offset?: number } = {}) {
  return request<TransactionPage>(`/bank/transactions${qs({ limit: 100, ...params })}`);
}

async function transactionHistory(filters: TransactionFilters): Promise<Transaction[]> {
  const limit = 200;
  const first = await transactions({ ...filters, limit });
  const items = [...first.items];

  while (items.length < first.total) {
    const page = await transactions({ ...filters, limit, offset: items.length });
    if (page.items.length === 0) break;
    items.push(...page.items);
  }
  return items;
}

export const api = {
  meta: () => request<Meta>('/api/meta'),
  balance: () => request<Balance>('/bank/account'),
  transactions,
  transactionHistory,
  categories: () => request<Category[]>('/bank/categories'),
  setCategory: (id: number, body: { category: string; remember: boolean; remember_by?: 'counterparty' | 'keyword'; keyword?: string }) =>
    request<{ transaction: Transaction; rule_created: boolean; reclassified_ids: number[] }>(
      `/bank/transactions/${id}/category`,
      { method: 'PATCH', body: JSON.stringify(body) },
    ),
  taxReserve: () => request<TaxReserveSuggestion[]>('/bank/tax-reserve'),
  prepareReserve: (transactionId: number) =>
    request<PaymentWithToken>(`/bank/tax-reserve/${transactionId}/draft`, { method: 'POST' }),
  payment: (id: number) => request<Payment>(`/bank/payments/${id}`),
  choosePartial: (id: number, token: string, conversationId?: string | null) =>
    request<PaymentWithToken>(`/bank/payments/${id}/partial${qs({ conversation_id: conversationId })}`, {
      method: 'POST',
      body: JSON.stringify({ token }),
    }),
  sendPaymentCode: (id: number, conversationId?: string | null) =>
    request<OtpSent>(`/bank/payments/${id}/send-code${qs({ conversation_id: conversationId })}`, { method: 'POST' }),
  confirmPayment: (id: number, token: string, otp: string, conversationId?: string | null) =>
    request<Payment>(`/bank/payments/${id}/confirm${qs({ conversation_id: conversationId })}`, {
      method: 'POST',
      body: JSON.stringify({ token, otp }),
    }),
  cancelPayment: (id: number, conversationId?: string | null) =>
    request<Payment>(`/bank/payments/${id}/cancel${qs({ conversation_id: conversationId })}`, { method: 'POST' }),
  taxDue: () => request<TaxSummary>('/bank/taxes/due'),
  taxSummary: (period: string) => request<TaxSummary>(`/bank/taxes/summary${qs({ period })}`),
  ledger: (period: string) => request<LedgerOut>(`/bank/ledger${qs({ period })}`),
  forecast: (horizonDays = 30) => request<ForecastOut>(`/bank/forecast${qs({ horizon_days: horizonDays })}`),
  audit: (limit = 200, requestsOnly?: boolean) =>
    request<AuditEvent[]>(`/api/audit${qs({ limit, requests_only: requestsOnly })}`),
};
