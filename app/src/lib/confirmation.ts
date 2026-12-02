/** Состояние карточки черновика: реквизиты → код из почты/Telegram → подпись. Чистый редьюсер. */
import type { Payment, PaymentWithToken } from '../api/types';

export type ConfirmAction = 'send_code' | 'confirm' | 'cancel' | 'partial' | 'refresh';

interface Draft {
  payment: PaymentWithToken;
  otp: string;
  channels: string[];
  recipients: string[];
  expiresInSeconds: number;
}

export type ConfirmationState =
  | { phase: 'idle' }
  | ({ phase: 'awaiting' } & Draft)
  | ({ phase: 'code_sent' } & Draft)
  | ({ phase: 'submitting'; action: ConfirmAction } & Draft)
  | { phase: 'executed'; payment: Payment }
  | { phase: 'cancelled'; payment: Payment }
  | ({ phase: 'failed'; action: ConfirmAction; error: string; canRetry: boolean } & Draft);

export type ConfirmationAction =
  | { type: 'request'; payment: PaymentWithToken }
  | { type: 'submit'; action: ConfirmAction }
  | { type: 'code_sent'; channels: string[]; recipients: string[]; expires_in_seconds: number }
  | { type: 'otp_changed'; value: string }
  | { type: 'succeeded'; payment: Payment }
  | { type: 'failed'; error: string; code?: string; payment?: PaymentWithToken }
  | { type: 'dismiss' };

export const initialConfirmation: ConfirmationState = { phase: 'idle' };

const draftOf = (s: ConfirmationState): Draft | null =>
  s.phase === 'awaiting' || s.phase === 'code_sent' || s.phase === 'submitting' || s.phase === 'failed'
    ? { payment: s.payment, otp: s.otp, channels: s.channels, recipients: s.recipients,
        expiresInSeconds: s.expiresInSeconds }
    : null;

export function confirmationReducer(state: ConfirmationState, action: ConfirmationAction): ConfirmationState {
  switch (action.type) {
    case 'request':
      return {
        phase: action.payment.status === 'awaiting_otp' ? 'code_sent' : 'awaiting',
        payment: action.payment, otp: '', channels: [], recipients: [], expiresInSeconds: 0,
      };
    case 'submit': {
      const d = draftOf(state);
      if (!d) return state;
      if (state.phase === 'submitting') return state;
      if (state.phase === 'failed' && !state.canRetry) return state;
      if (action.action === 'confirm' && !/^\d{6}$/.test(d.otp)) return state;
      return { ...d, phase: 'submitting', action: action.action };
    }
    case 'code_sent': {
      const d = draftOf(state);
      if (!d) return state;
      return {
        ...d, phase: 'code_sent', otp: '', channels: action.channels, recipients: action.recipients,
        expiresInSeconds: action.expires_in_seconds,
      };
    }
    case 'otp_changed': {
      if (state.phase !== 'awaiting' && state.phase !== 'code_sent' && state.phase !== 'failed') return state;
      return { ...state, otp: action.value.replace(/\D/g, '').slice(0, 6) };
    }
    case 'succeeded': {
      if (state.phase !== 'submitting') return state;
      if (action.payment.status === 'executed') return { phase: 'executed', payment: action.payment };
      if (action.payment.status === 'cancelled') return { phase: 'cancelled', payment: action.payment };
      return { ...draftOf(state)!, phase: 'failed', action: state.action,
               error: action.payment.failure_reason ?? 'Платёж не исполнен', canRetry: false };
    }
    case 'failed': {
      if (state.phase !== 'submitting') return state;
      return { ...draftOf(state)!, payment: action.payment ?? state.payment,
               phase: 'failed', action: state.action, error: action.error,
               canRetry: action.code === 'cash_gap' || action.code === 'network_error' ||
                         (state.action === 'send_code' && action.code === 'notify_unavailable') ||
                         state.action === 'partial' || state.action === 'refresh' };
    }
    case 'dismiss':
      return state.phase === 'submitting' ? state : initialConfirmation;
    default:
      return state;
  }
}

export const isSheetOpen = (s: ConfirmationState) => s.phase !== 'idle';
