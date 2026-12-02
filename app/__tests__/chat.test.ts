import AsyncStorage from '@react-native-async-storage/async-storage';
import type { PaymentWithToken } from '../src/api/types';
import { streamChat } from '../src/api/stream';
import { useChat } from '../src/store/chat';

jest.mock('@react-native-async-storage/async-storage', () => ({
  getItem: jest.fn().mockResolvedValue(null),
  setItem: jest.fn().mockResolvedValue(undefined),
  removeItem: jest.fn().mockResolvedValue(undefined),
}));
jest.mock('../src/api/client', () => ({ api: {} }));
jest.mock('../src/api/stream', () => ({ streamChat: jest.fn() }));

it('показывает полный ответ до открытия карточки подтверждения', async () => {
  jest.useFakeTimers();
  try {
    await jest.advanceTimersByTimeAsync(0);
    const payment = { id: 7, status: 'draft' } as PaymentWithToken;
    const text = 'Черновик готов. Проверь сумму и запроси код в карточке.';
    jest.mocked(streamChat).mockImplementation(async (_request, onEvent) => {
      onEvent({ type: 'confirmation_required', payment });
      onEvent({ type: 'done', text, conversation_id: 'c1', steps: [] });
    });

    const sent = useChat.getState().send('скинь 500 на накопления');
    await jest.advanceTimersByTimeAsync(250);
    expect(useChat.getState().messages.at(-1)?.text).toBe(text);
    expect(useChat.getState().confirmation.phase).toBe('idle');

    await jest.advanceTimersByTimeAsync(1900);
    expect(useChat.getState().confirmation.phase).toBe('idle');
    await jest.advanceTimersByTimeAsync(100);
    expect(useChat.getState().confirmation.phase).toBe('awaiting');
    await sent;
  } finally {
    useChat.getState().reset();
    jest.useRealTimers();
  }
});


it('сохраняет отдельные чаты и продолжает открытый диалог', async () => {
  const mockStream = jest.mocked(streamChat);
  mockStream.mockImplementation(async (request, onEvent) => {
    const id = request.conversation_id ?? request.message;
    if (!id) throw new Error('Missing chat ID');
    onEvent({ type: 'done', text: 'Готово', conversation_id: id, steps: [] });
  });

  useChat.getState().reset();
  await useChat.getState().send('Первый чат');
  const first = useChat.getState().history[0];
  useChat.getState().reset();
  expect(useChat.getState().conversationId).toBeNull();
  expect(useChat.getState().messages).toEqual([]);

  await useChat.getState().send('Второй чат');
  expect(useChat.getState().history.map((item) => item.title)).toEqual(
    expect.arrayContaining(['Первый чат', 'Второй чат']),
  );

  useChat.getState().openChat(first.id);
  expect(useChat.getState().messages).toEqual(first.messages);
  await useChat.getState().send('Продолжение');
  expect(mockStream).toHaveBeenLastCalledWith(
    expect.objectContaining({ conversation_id: first.conversationId }), expect.any(Function),
  );
  expect(AsyncStorage.setItem).toHaveBeenCalledWith(
    'risk.chat-history.v2', expect.stringContaining('Первый чат'),
  );
});
