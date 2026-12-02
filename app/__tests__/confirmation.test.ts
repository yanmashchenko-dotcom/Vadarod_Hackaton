import type { Payment, PaymentWithToken } from '../src/api/types';
import { confirmationReducer, initialConfirmation, isSheetOpen } from '../src/lib/confirmation';

const pending = { id: 1, status: 'draft', amount: 1200, confirm_token: 'secret' } as unknown as PaymentWithToken;
const executed = { ...pending, status: 'executed' } as unknown as Payment;
const cancelled = { ...pending, status: 'cancelled' } as unknown as Payment;
const codeSent = { type: 'code_sent' as const, channels: ['telegram'], recipients: ['t***4321'], expires_in_seconds: 300 };

describe('состояние черновика: реквизиты → код → подпись', () => {
  it('awaiting → code_sent → submitting → executed', () => {
    let s = confirmationReducer(initialConfirmation, { type: 'request', payment: pending });
    expect(s.phase).toBe('awaiting');
    expect(isSheetOpen(s)).toBe(true);

    s = confirmationReducer(s, { type: 'submit', action: 'send_code' });
    expect(s).toMatchObject({ phase: 'submitting', action: 'send_code' });
    s = confirmationReducer(s, codeSent);
    expect(s).toMatchObject({ phase: 'code_sent', channels: ['telegram'], otp: '' });

    expect(confirmationReducer(s, { type: 'submit', action: 'confirm' })).toBe(s); // код не введён
    s = confirmationReducer(s, { type: 'otp_changed', value: '12a34567' });
    expect(s).toMatchObject({ otp: '123456' });
    s = confirmationReducer(s, { type: 'submit', action: 'confirm' });
    expect(s).toMatchObject({ phase: 'submitting', action: 'confirm' });
    s = confirmationReducer(s, { type: 'succeeded', payment: executed });
    expect(s.phase).toBe('executed');
  });

  it('отмена и повторная отправка кода', () => {
    let s = confirmationReducer(initialConfirmation, { type: 'request', payment: pending });
    s = confirmationReducer(s, { type: 'submit', action: 'cancel' });
    s = confirmationReducer(s, { type: 'succeeded', payment: cancelled });
    expect(s.phase).toBe('cancelled');

    let t = confirmationReducer(initialConfirmation, { type: 'request', payment: pending });
    t = confirmationReducer(t, { type: 'submit', action: 'send_code' });
    t = confirmationReducer(t, codeSent);
    t = confirmationReducer(t, { type: 'submit', action: 'send_code' });
    expect(t.phase).toBe('submitting');
  });

  it('нельзя отправить повторно, пока идёт запрос, и нельзя закрыть', () => {
    let s = confirmationReducer(initialConfirmation, { type: 'request', payment: pending });
    s = confirmationReducer(s, { type: 'submit', action: 'send_code' });
    expect(confirmationReducer(s, { type: 'submit', action: 'send_code' })).toBe(s);
    expect(confirmationReducer(s, { type: 'dismiss' })).toBe(s);
  });

  it('сетевую ошибку можно повторить тем же действием, бизнес-отказ — нет', () => {
    let s = confirmationReducer(initialConfirmation, { type: 'request', payment: pending });
    s = confirmationReducer(s, { type: 'submit', action: 'send_code' });
    const net = confirmationReducer(s, { type: 'failed', error: 'Нет связи', code: 'network_error' });
    expect(net).toMatchObject({ phase: 'failed', action: 'send_code', canRetry: true });
    expect(confirmationReducer(net, { type: 'submit', action: 'send_code' }).phase).toBe('submitting');

    const biz = confirmationReducer(s, { type: 'failed', error: 'Не настроен канал', code: 'otp_channel_not_configured' });
    expect(biz).toMatchObject({ phase: 'failed', canRetry: false });
    expect(confirmationReducer(biz, { type: 'submit', action: 'send_code' })).toBe(biz);
  });

  it('повторяет отправку кода из той же карточки после сбоя канала', () => {
    const draft = confirmationReducer(initialConfirmation, { type: 'request', payment: pending });
    const sending = confirmationReducer(draft, { type: 'submit', action: 'send_code' });
    const failed = confirmationReducer(sending, {
      type: 'failed', error: 'Код не отправлен', code: 'notify_unavailable',
    });
    expect(failed).toMatchObject({ phase: 'failed', action: 'send_code', canRetry: true, payment: pending });
    const retry = confirmationReducer(failed, { type: 'submit', action: 'send_code' });
    expect(confirmationReducer(retry, codeSent)).toMatchObject({ phase: 'code_sent', payment: pending, otp: '' });
  });

  it('succeeded без submit игнорируется', () => {
    expect(confirmationReducer(initialConfirmation, { type: 'succeeded', payment: executed }).phase).toBe('idle');
  });
});
