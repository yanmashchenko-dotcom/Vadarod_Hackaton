/** Состояние карточки подтверждения платежа (чистый редьюсер — легко тестировать). */
import type { Payment, PaymentWithToken } from '../api/types';

export type ConfirmationState =
  | { phase: 'idle' }
  | { phase: 'awaiting'; payment: PaymentWithToken }
  | { phase: 'submitting'; payment: PaymentWithToken; action: 'confirm' | 'cancel' }
  | { phase: 'executed'; payment: Payment }
  | { phase: 'cancelled'; payment: Payment }
  | { phase: 'failed'; payment: PaymentWithToken; error: string; canRetry: boolean };

export type ConfirmationAction =
  | { type: 'request'; payment: PaymentWithToken }
  | { type: 'submit'; action: 'confirm' | 'cancel' }
  | { type: 'succeeded'; payment: Payment }
  | { type: 'failed'; error: string; code?: string }
  | { type: 'dismiss' };

export const initialConfirmation: ConfirmationState = { phase: 'idle' };

export function confirmationReducer(state: ConfirmationState, action: ConfirmationAction): ConfirmationState {
  switch (action.type) {
    case 'request':
      return { phase: 'awaiting', payment: action.payment };
    case 'submit':
      if (state.phase !== 'awaiting' && !(state.phase === 'failed' && state.canRetry)) return state;
      return { phase: 'submitting', payment: state.payment, action: action.action };
    case 'succeeded':
      if (state.phase !== 'submitting') return state;
      return action.payment.status === 'executed'
        ? { phase: 'executed', payment: action.payment }
        : action.payment.status === 'cancelled'
          ? { phase: 'cancelled', payment: action.payment }
          : { phase: 'failed', payment: state.payment, error: action.payment.failure_reason ?? 'Платёж не исполнен', canRetry: false };
    case 'failed': {
      if (state.phase !== 'submitting') return state;
      // Повтор имеет смысл только при сетевой ошибке; бизнес-отказы (нет средств, статус изменился) — окончательные
      const canRetry = action.code === 'network_error';
      return { phase: 'failed', payment: state.payment, error: action.error, canRetry };
    }
    case 'dismiss':
      return state.phase === 'submitting' ? state : initialConfirmation;
    default:
      return state;
  }
}

export const isSheetOpen = (s: ConfirmationState) => s.phase !== 'idle';
