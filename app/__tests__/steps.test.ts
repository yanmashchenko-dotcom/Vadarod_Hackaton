import type { AgentEvent, PaymentWithToken } from '../src/api/types';
import { NdjsonParser, Utf8StreamDecoder } from '../src/lib/ndjson';
import { applyEvent, currentStep, splitExplanation, type AssistantMessage } from '../src/lib/steps';

const empty = (): AssistantMessage => ({ id: 'a1', role: 'assistant', text: '', steps: [], status: 'streaming' });

const payment = { id: 7, status: 'pending_confirmation', amount: 1200, confirm_token: 'tok' } as unknown as PaymentWithToken;

function run(events: AgentEvent[]) {
  let msg = empty();
  const extras: ReturnType<typeof applyEvent>[] = [];
  for (const ev of events) {
    const r = applyEvent(msg, ev);
    msg = r.message;
    extras.push(r);
  }
  return { msg, extras };
}

describe('applyEvent: шаги агента', () => {
  it('собирает текст и цепочку инструментов', () => {
    const { msg, extras } = run([
      { type: 'run_started', run_id: 'r', conversation_id: 'c1' },
      { type: 'text_delta', text: 'Проверяю' },
      { type: 'tool_call', id: 't1', name: 'get_balance', title: 'Баланс', icon: 'wallet-outline', input: {} },
      { type: 'tool_result', id: 't1', name: 'get_balance', title: 'Баланс', icon: 'wallet-outline', input: {}, ok: true, summary: 'Баланс: 100', output: {}, duration_ms: 3 },
      { type: 'text_delta', text: 'Готово' },
      { type: 'done', text: '', conversation_id: 'c1', steps: [] },
    ]);
    expect(extras[0].conversationId).toBe('c1');
    expect(msg.text).toBe('Проверяю\n\nГотово');
    expect(msg.steps).toHaveLength(1);
    expect(msg.steps[0]).toMatchObject({ status: 'ok', summary: 'Баланс: 100', durationMs: 3 });
    expect(msg.status).toBe('done');
  });

  it('показывает итоговый вопрос, даже если его не было в потоковом тексте', () => {
    const question = 'Кому перевести — ООО «Ромашка» или ООО «Ромашка-Плюс»?';
    const { msg } = run([
      { type: 'text_delta', text: 'Проверяю получателя…' },
      { type: 'done', text: question, conversation_id: 'c1', steps: [] },
    ]);
    expect(msg.text).toBe(question);
  });

  it('помечает ошибку инструмента и показывает текущий шаг', () => {
    let { msg } = run([{ type: 'tool_call', id: 't1', name: 'create_payment', title: 'Платёж', icon: 'x', input: {} }]);
    expect(currentStep(msg)?.id).toBe('t1');
    msg = applyEvent(msg, { type: 'tool_result', id: 't1', name: 'create_payment', title: 'Платёж', icon: 'x', input: {}, ok: false, summary: 'Недостаточно средств', output: {}, duration_ms: 1 }).message;
    expect(msg.steps[0].status).toBe('error');
    expect(currentStep(msg)).toBeUndefined();
  });

  it('confirmation_required открывает подтверждение', () => {
    const r = applyEvent(empty(), { type: 'confirmation_required', payment });
    expect(r.confirmation?.id).toBe(7);
    expect(r.message.paymentId).toBe(7);
    expect(r.dataChanged).toBe(true);
  });

  it('ошибка не перетирается событием done', () => {
    const { msg } = run([
      { type: 'error', message: 'LLM не настроен', retryable: false },
      { type: 'done', text: '', conversation_id: 'c', steps: [] },
    ]);
    expect(msg.status).toBe('error');
    expect(msg.error?.message).toBe('LLM не настроен');
  });
});

describe('splitExplanation', () => {
  it('отделяет блок «Что я сделал и почему»', () => {
    const r = splitExplanation('На счёте **1 200 BYN**.\n\nЧто я сделал и почему:\n• вызвал get_balance\n- данные из банка');
    expect(r.answer).toBe('На счёте **1 200 BYN**.');
    expect(r.explanation).toEqual(['вызвал get_balance', 'данные из банка']);
  });
  it('сохраняет видимый текст, если модель начала с заголовка объяснения', () => {
    expect(splitExplanation('Что я сделал и почему:\n• Всё хорошо! А у тебя?')).toEqual({
      answer: 'Всё хорошо! А у тебя?', explanation: [],
    });
  });
  it('без маркера — весь текст ответ', () => {
    expect(splitExplanation('Привет')).toEqual({ answer: 'Привет', explanation: [] });
  });
});

describe('NDJSON', () => {
  it('склеивает строки, разрезанные между кусками', () => {
    const p = new NdjsonParser();
    expect(p.push('{"a":1}\n{"b"')).toEqual([{ a: 1 }]);
    expect(p.push(':2}\n')).toEqual([{ b: 2 }]);
    expect(p.flush()).toEqual([]);
  });
  it('UTF-8 декодер не ломает кириллицу на границе кусков', () => {
    const bytes = new TextEncoder().encode('Ромашка');
    const d = new Utf8StreamDecoder();
    const text = d.decode(bytes.slice(0, 3)) + d.decode(bytes.slice(3));
    expect(text).toBe('Ромашка');
  });
});
