/** Состояние чата и подтверждения платежа (Zustand). Логика переходов — в lib/steps и lib/confirmation. */
import { create } from 'zustand';

import { api, ApiError } from '../api/client';
import { streamChat } from '../api/stream';
import type { AgentEvent, ChatRequest } from '../api/types';
import { confirmationReducer, initialConfirmation, type ConfirmationAction, type ConfirmationState } from '../lib/confirmation';
import { applyEvent, type AssistantMessage, type ChatMessage } from '../lib/steps';

let seq = 0;
const nextId = (p: string) => `${p}-${Date.now().toString(36)}-${(seq++).toString(36)}`;

interface ChatState {
  messages: ChatMessage[];
  conversationId: string | null;
  busy: boolean;
  /** Последнее сообщение агента, чьи шаги показывает боковая панель */
  selectedMessageId: string | null;
  confirmation: ConfirmationState;
  /** Увеличивается, когда данные счёта изменились — вкладки перезагружают данные */
  dataVersion: number;
  send: (text: string) => Promise<void>;
  confirmPayment: () => Promise<void>;
  cancelPayment: () => Promise<void>;
  dismissConfirmation: () => void;
  selectMessage: (id: string) => void;
  reset: () => void;
  bumpData: () => void;
}

export const useChat = create<ChatState>((set, get) => {
  const dispatchConfirmation = (action: ConfirmationAction) =>
    set((s) => ({ confirmation: confirmationReducer(s.confirmation, action) }));

  const updateAssistant = (id: string, fn: (m: AssistantMessage) => AssistantMessage) =>
    set((s) => ({ messages: s.messages.map((m) => (m.id === id && m.role === 'assistant' ? fn(m) : m)) }));

  /** Запуск агента: текстом пользователя или событием интерфейса (нажатие кнопки в карточке). */
  const runAgent = async (req: Omit<ChatRequest, 'conversation_id'>, userText?: string) => {
    if (get().busy) return;
    const assistant: AssistantMessage = { id: nextId('a'), role: 'assistant', text: '', steps: [], status: 'streaming' };
    const added: ChatMessage[] = userText ? [{ id: nextId('u'), role: 'user', text: userText }, assistant] : [assistant];
    set((s) => ({ messages: [...s.messages, ...added], busy: true, selectedMessageId: assistant.id }));

    const onEvent = (ev: AgentEvent) => {
      const current = get().messages.find((m) => m.id === assistant.id) as AssistantMessage | undefined;
      if (!current) return;
      const r = applyEvent(current, ev);
      updateAssistant(assistant.id, () => r.message);
      if (r.conversationId) set({ conversationId: r.conversationId });
      if (r.confirmation) dispatchConfirmation({ type: 'request', payment: r.confirmation });
      if (r.dataChanged) get().bumpData();
    };

    try {
      await streamChat({ ...req, conversation_id: get().conversationId }, onEvent);
    } catch (e) {
      const message = e instanceof ApiError ? e.message : 'Не удалось получить ответ агента. Попробуйте ещё раз.';
      updateAssistant(assistant.id, (m) => ({ ...m, status: 'error', error: { message, retryable: true } }));
    } finally {
      updateAssistant(assistant.id, (m) => (m.status === 'streaming' ? { ...m, status: 'done' } : m));
      set({ busy: false });
    }
  };

  const decide = async (action: 'confirm' | 'cancel') => {
    const c = get().confirmation;
    if (c.phase !== 'awaiting' && !(c.phase === 'failed' && c.canRetry)) return;
    const payment = c.payment;
    dispatchConfirmation({ type: 'submit', action });
    try {
      const conv = get().conversationId;
      const result = action === 'confirm'
        ? await api.confirmPayment(payment.id, payment.confirm_token, conv)
        : await api.cancelPayment(payment.id, conv);
      dispatchConfirmation({ type: 'succeeded', payment: result });
      get().bumpData();
      // Агент отчитывается об итоге (статус он сверяет с банком сам)
      void runAgent({ event: { type: action === 'confirm' ? 'payment_confirmed' : 'payment_cancelled', payment_id: payment.id } });
    } catch (e) {
      const err = e instanceof ApiError ? e : new ApiError('Ошибка при обработке платежа', 'error', 0);
      dispatchConfirmation({ type: 'failed', error: err.message, code: err.code });
      get().bumpData();
    }
  };

  return {
    messages: [],
    conversationId: null,
    busy: false,
    selectedMessageId: null,
    confirmation: initialConfirmation,
    dataVersion: 0,
    send: async (text) => {
      const t = text.trim();
      if (t) await runAgent({ message: t }, t);
    },
    confirmPayment: () => decide('confirm'),
    cancelPayment: () => decide('cancel'),
    dismissConfirmation: () => dispatchConfirmation({ type: 'dismiss' }),
    selectMessage: (id) => set({ selectedMessageId: id }),
    reset: () => set({ messages: [], conversationId: null, selectedMessageId: null, confirmation: initialConfirmation }),
    bumpData: () => set((s) => ({ dataVersion: s.dataVersion + 1 })),
  };
});
