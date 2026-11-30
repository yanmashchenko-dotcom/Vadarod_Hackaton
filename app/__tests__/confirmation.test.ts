import type { Payment, PaymentWithToken } from '../src/api/types';
import { confirmationReducer, initialConfirmation, isSheetOpen } from '../src/lib/confirmation';

const pending = { id: 1, status: 'pending_confirmation', amount: 1200, confirm_token: 'secret' } as unknown as PaymentWithToken;
const executed = { ...pending, status: 'executed' } as unknown as Payment;
const cancelled = { ...pending, status: 'cancelled' } as unknown as Payment;

describe('состояние подтверждения платежа', () => {
  it('awaiting → submitting → executed', () => {
    let s = confirmationReducer(initialConfirmation, { type: 'request', payment: pending });
    expect(s.phase).toBe('awaiting');
    expect(isSheetOpen(s)).toBe(true);
    s = confirmationReducer(s, { type: 'submit', action: 'confirm' });
    expect(s).toMatchObject({ phase: 'submitting', action: 'confirm' });
    s = confirmationReducer(s, { type: 'succeeded', payment: executed });
    expect(s.phase).toBe('executed');
  });

  it('отмена', () => {
    let s = confirmationReducer(initialConfirmation, { type: 'request', payment: pending });
    s = confirmationReducer(s, { type: 'submit', action: 'cancel' });
    s = confirmationReducer(s, { type: 'succeeded', payment: cancelled });
    expect(s.phase).toBe('cancelled');
  });

  it('нельзя отправить повторно, пока идёт запрос, и нельзя закрыть', () => {
    let s = confirmationReducer(initialConfirmation, { type: 'request', payment: pending });
    s = confirmationReducer(s, { type: 'submit', action: 'confirm' });
    expect(confirmationReducer(s, { type: 'submit', action: 'confirm' })).toBe(s);
    expect(confirmationReducer(s, { type: 'dismiss' })).toBe(s);
  });

  it('сетевую ошибку можно повторить, бизнес-отказ — нет', () => {
    let s = confirmationReducer(initialConfirmation, { type: 'request', payment: pending });
    s = confirmationReducer(s, { type: 'submit', action: 'confirm' });
    const net = confirmationReducer(s, { type: 'failed', error: 'Нет связи', code: 'network_error' });
    expect(net).toMatchObject({ phase: 'failed', canRetry: true });
    expect(confirmationReducer(net, { type: 'submit', action: 'confirm' }).phase).toBe('submitting');

    const biz = confirmationReducer(s, { type: 'failed', error: 'Недостаточно средств', code: 'insufficient_funds' });
    expect(biz).toMatchObject({ phase: 'failed', canRetry: false });
    expect(confirmationReducer(biz, { type: 'submit', action: 'confirm' })).toBe(biz);
  });

  it('succeeded без submit игнорируется', () => {
    const s = confirmationReducer(initialConfirmation, { type: 'succeeded', payment: executed });
    expect(s.phase).toBe('idle');
  });
});
