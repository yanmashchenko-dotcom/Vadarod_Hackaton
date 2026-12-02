/** Состояние чата и черновика платежа (Zustand). Логика переходов — в lib/steps и lib/confirmation. */
import AsyncStorage from '@react-native-async-storage/async-storage';
import { create } from 'zustand';

import { api, ApiError } from '../api/client';
import { streamChat } from '../api/stream';
import type { AgentEvent, BankDocument, ChatRequest } from '../api/types';
import {
  confirmationReducer, initialConfirmation, type ConfirmAction, type ConfirmationAction, type ConfirmationState,
} from '../lib/confirmation';
import { applyEvent, type AssistantMessage, type ChatMessage } from '../lib/steps';

const CONFIRMATION_READING_DELAY_MS = 2000;

let seq = 0;
const nextId = (p: string) => `${p}-${Date.now().toString(36)}-${(seq++).toString(36)}`;

export interface SavedChat {
  id: string;
  conversationId: string | null;
  title: string;
  messages: ChatMessage[];
}

const CHAT_HISTORY_KEY = 'risk.chat-history.v2';

interface ChatState {
  history: SavedChat[];
  historyReady: boolean;
  historyUnavailable: boolean;
  openChat: (id: string) => void;
  messages: ChatMessage[];
  conversationId: string | null;
  busy: boolean;
  confirmation: ConfirmationState;
  /** Черновик документа из события агента (EAV-реквизиты) */
  document: BankDocument | null;
  /** Увеличивается, когда данные счёта изменились — вкладки перезагружают данные */
  dataVersion: number;
  send: (text: string) => Promise<void>;
  requestCode: () => Promise<void>;
  setOtp: (value: string) => void;
  confirmPayment: () => Promise<void>;
  cancelPayment: () => Promise<void>;
  dismissConfirmation: () => void;
  openReserveDraft: (transactionId: number) => Promise<void>;
  choosePartial: () => Promise<void>;
  refreshPaymentRisk: () => Promise<void>;
  reset: () => void;
  bumpData: () => void;
}

export const useChat = create<ChatState>((set, get) => {
  let storageWrite = Promise.resolve();
  const saveCurrentChat = () => {
    const { conversationId, messages, history } = get();
    const first = messages.find((m) => m.role === 'user');
    if (!first) return;
    const chat = { id: first.id, conversationId, title: first.text, messages };
    const updated = [chat, ...history.filter((item) => item.id !== chat.id)];
    set({ history: updated });
    storageWrite = storageWrite.then(() => AsyncStorage.setItem(CHAT_HISTORY_KEY, JSON.stringify(updated)))
      .then(() => set({ historyUnavailable: false }))
      .catch(() => set({ historyUnavailable: true }));
  };

  void AsyncStorage.removeItem('risk.chat-history.v1').catch(() => set({ historyUnavailable: true }));
  void AsyncStorage.getItem(CHAT_HISTORY_KEY).then((value) => {
    const history: unknown = value ? JSON.parse(value) : [];
    if (!Array.isArray(history)) throw new Error('Invalid chat history');
    set({ history, historyReady: true });
  }).catch(() => set({ historyReady: true, historyUnavailable: true }));

  const canSwitchChat = () => {
    const { busy, confirmation } = get();
    return !busy && confirmation.phase !== 'submitting';
  };

  const dispatchConfirmation = (action: ConfirmationAction) =>
    set((s) => ({ confirmation: confirmationReducer(s.confirmation, action) }));

  const updateAssistant = (id: string, fn: (m: AssistantMessage) => AssistantMessage) =>
    set((s) => ({ messages: s.messages.map((m) => (m.id === id && m.role === 'assistant' ? fn(m) : m)) }));

  /** Запуск агента: текстом пользователя или событием интерфейса (нажатие кнопки в карточке). */
  const runAgent = async (req: Omit<ChatRequest, 'conversation_id'>, userText?: string) => {
    if (get().busy || !get().historyReady) return;
    const assistant: AssistantMessage = { id: nextId('a'), role: 'assistant', text: '', steps: [], status: 'streaming' };
    const added: ChatMessage[] = userText ? [{ id: nextId('u'), role: 'user', text: userText }, assistant] : [assistant];
    set((s) => ({ messages: [...s.messages, ...added], busy: true }));

    const applyAgentEvent = (ev: AgentEvent) => {
      const current = get().messages.find((m) => m.id === assistant.id) as AssistantMessage | undefined;
      if (!current) return;
      const r = applyEvent(current, ev);
      updateAssistant(assistant.id, () => r.message);
      if (r.conversationId) set({ conversationId: r.conversationId });
      if (r.confirmation) {
        dispatchConfirmation({ type: 'request', payment: r.confirmation });
        set({ document: r.document ?? null });
      }
      if (r.document && !r.confirmation) set({ document: r.document });
      if (r.dataChanged) get().bumpData();
    };

    let pendingText = '';
    let textTimer: ReturnType<typeof setTimeout> | undefined;
    const flushText = () => {
      clearTimeout(textTimer);
      textTimer = undefined;
      if (!pendingText) return;
      const text = pendingText;
      pendingText = '';
      applyAgentEvent({ type: 'text_delta', text });
    };
    let finalReveal: Promise<void> | undefined;
    let pendingConfirmation: Extract<AgentEvent, { type: 'confirmation_required' | 'draft_updated' }> | undefined;
    const revealFinal = async (ev: Extract<AgentEvent, { type: 'done' }>) => {
      const current = get().messages.find((m) => m.id === assistant.id);
      if (!current) return;
      const prefix = ev.text.startsWith(current.text) ? current.text : '';
      const words = ev.text.slice(prefix.length).match(/\s*\S+\s*/g) ?? [];
      if (words.length > 2) {
        const batch = Math.max(2, Math.ceil(words.length / 14));
        let visible = prefix;
        for (let i = 0; i < words.length; i += batch) {
          if (i > 0) await new Promise<void>((resolve) => setTimeout(resolve, 55));
          if (!get().messages.some((m) => m.id === assistant.id)) return;
          visible += words.slice(i, i + batch).join('');
          updateAssistant(assistant.id, (m) => ({ ...m, text: visible }));
        }
      }
      applyAgentEvent(ev);
    };
    const onEvent = (ev: AgentEvent) => {
      if (ev.type === 'text_delta') {
        pendingText += ev.text;
        textTimer ??= setTimeout(flushText, 80);
        return;
      }
      flushText();
      if (ev.type === 'confirmation_required' || (ev.type === 'draft_updated' && ev.payment)) {
        pendingConfirmation = ev;
        return;
      }
      if (ev.type === 'done') finalReveal = revealFinal(ev);
      else applyAgentEvent(ev);
    };

    try {
      await streamChat({ ...req, conversation_id: get().conversationId }, onEvent);
      await finalReveal;
    } catch (e) {
      const message = e instanceof ApiError ? e.message : 'Не удалось получить ответ агента. Попробуйте ещё раз.';
      updateAssistant(assistant.id, (m) => ({ ...m, status: 'error', error: { message, retryable: true } }));
    } finally {
      flushText();
      updateAssistant(assistant.id, (m) => (m.status === 'streaming' ? { ...m, status: 'done' } : m));
      if (pendingConfirmation) {
        const response = get().messages.find((m) => m.id === assistant.id);
        if (response?.text.trim()) {
          await new Promise<void>((resolve) => setTimeout(resolve, CONFIRMATION_READING_DELAY_MS));
        }
        applyAgentEvent(pendingConfirmation);
      }
      saveCurrentChat();
      set({ busy: false });
    }
  };

  /** Явное согласие пользователя: отправить код на его почту/в Telegram. */
  const decide = async (action: ConfirmAction) => {
    const c = get().confirmation;
    if (c.phase !== 'awaiting' && c.phase !== 'code_sent' && !(c.phase === 'failed' && c.canRetry)) return;
    const payment = c.payment;
    const otp = c.otp;
    const conv = get().conversationId;
    dispatchConfirmation({ type: 'submit', action });
    try {
      if (action === 'refresh') {
        const updated = await api.payment(payment.id);
        if (updated.status === 'draft' || updated.status === 'awaiting_otp' || updated.status === 'pending_confirmation') {
          dispatchConfirmation({ type: 'request', payment: { ...updated, confirm_token: payment.confirm_token } });
        } else {
          dispatchConfirmation({ type: 'succeeded', payment: updated });
        }
      } else if (action === 'partial') {
        const updated = await api.choosePartial(payment.id, payment.confirm_token, conv);
        dispatchConfirmation({ type: 'request', payment: updated });
        set((s) => ({
          document: s.document ? {
            ...s.document,
            attributes: { ...s.document.attributes, COMMON_COLUMNS_AMOUNT: updated.amount.toFixed(2) },
          } : null,
        }));
      } else if (action === 'send_code') {
        const sent = await api.sendPaymentCode(payment.id, conv);
        dispatchConfirmation({ type: 'code_sent', channels: sent.channels, recipients: sent.recipients,
                               expires_in_seconds: sent.expires_in_seconds });
      } else if (action === 'confirm') {
        const result = await api.confirmPayment(payment.id, payment.confirm_token, otp, conv);
        dispatchConfirmation({ type: 'succeeded', payment: result });
        get().bumpData();
        const receipt = result.receipt;
        if (receipt) {
          set((s) => ({
            messages: [...s.messages, { id: nextId('a'), role: 'assistant', text: '', steps: [], status: 'done', receipt }],
          }));
        }
        void runAgent({ event: { type: 'payment_confirmed', payment_id: payment.id } });
      } else {
        const result = await api.cancelPayment(payment.id, conv);
        dispatchConfirmation({ type: 'succeeded', payment: result });
        get().bumpData();
        void runAgent({ event: { type: 'payment_cancelled', payment_id: payment.id } });
      }
    } catch (e) {
      const err = e instanceof ApiError ? e : new ApiError('Ошибка при обработке платежа', 'error', 0);
      const refreshed = err.code === 'cash_gap'
        ? { ...payment, risk: err.details.risk as typeof payment.risk,
            balance_now: Number(err.details.balance), balance_after: Number(err.details.balance) - payment.amount }
        : undefined;
      dispatchConfirmation({ type: 'failed', error: err.message, code: err.code, payment: refreshed });
      get().bumpData();
    }
  };

  return {
    history: [],
    historyReady: false,
    historyUnavailable: false,
    openChat: (id) => {
      if (!canSwitchChat()) return;
      const chat = get().history.find((item) => item.id === id);
      if (!chat) return;
      set({ messages: chat.messages, conversationId: chat.conversationId,
            confirmation: initialConfirmation, document: null });
    },
    messages: [],
    conversationId: null,
    busy: false,
    confirmation: initialConfirmation,
    document: null,
    dataVersion: 0,
    send: async (text) => {
      const t = text.trim();
      if (t) await runAgent({ message: t }, t);
    },
    requestCode: () => decide('send_code'),
    setOtp: (value) => dispatchConfirmation({ type: 'otp_changed', value }),
    confirmPayment: () => decide('confirm'),
    cancelPayment: () => decide('cancel'),
    dismissConfirmation: () => dispatchConfirmation({ type: 'dismiss' }),
    openReserveDraft: async (transactionId) => {
      if (get().busy || get().confirmation.phase === 'submitting') {
        throw new Error('Дождитесь завершения текущего действия.');
      }
      const payment = await api.prepareReserve(transactionId);
      dispatchConfirmation({ type: 'request', payment });
      set({ document: null });
    },
    choosePartial: () => decide('partial'),
    refreshPaymentRisk: () => decide('refresh'),
    reset: () => {
      if (!canSwitchChat()) return;
      set({ messages: [], conversationId: null, confirmation: initialConfirmation, document: null });
    },
    bumpData: () => set((s) => ({ dataVersion: s.dataVersion + 1 })),
  };
});
