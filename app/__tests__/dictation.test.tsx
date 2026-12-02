import { act, type ReactNode } from 'react';

import { Composer } from '../src/components/Composer';

jest.mock('../src/lib/useNativeDictation', () => ({ useNativeDictation: () => null }));
jest.mock('@expo/vector-icons', () => ({ Ionicons: () => null }));
jest.mock('react-native', () => {
  const React = require('react');
  return {
    Platform: { OS: 'web' },
    StyleSheet: { create: (styles: unknown) => styles },
    View: 'div',
    TextInput: ({ value, accessibilityLabel }: { value: string; accessibilityLabel: string }) =>
      React.createElement('input', { value, readOnly: true, 'aria-label': accessibilityLabel }),
    Pressable: ({ onPress, children, accessibilityLabel, disabled }: {
      onPress: () => void; children: unknown; accessibilityLabel: string; disabled?: boolean;
    }) => React.createElement('button', { onClick: onPress, disabled, 'aria-label': accessibilityLabel }, children),
  };
});

it('dictates from the chat microphone with the prefixed mobile browser API', async () => {
  const start = jest.fn();
  const onSend = jest.fn();
  let active: MobileRecognition | undefined;
  class MobileRecognition {
    lang = '';
    interimResults = false;
    onresult?: (event: { results: { transcript: string }[][] }) => void;
    onend?: () => void;
    abort() {}
    start() {
      active = this;
      start();
    }
    stop() {
      this.onend?.();
    }
  }

  jest.replaceProperty(PlatformGlobals, 'IS_REACT_ACT_ENVIRONMENT', true);
  jest.replaceProperty(PlatformGlobals, 'isSecureContext', true);
  jest.replaceProperty(PlatformGlobals, 'SpeechRecognition', undefined);
  jest.replaceProperty(PlatformGlobals, 'webkitSpeechRecognition', MobileRecognition);
  const { JSDOM } = require('jsdom') as { JSDOM: new () => { window: Window & typeof globalThis } };
  const dom = new JSDOM();
  jest.replaceProperty(PlatformGlobals, 'window', dom.window);
  jest.replaceProperty(PlatformGlobals, 'document', dom.window.document);
  const { createRoot } = require('react-dom/client') as {
    createRoot: (container: HTMLElement) => { render: (node: ReactNode) => void; unmount: () => void };
  };
  const container = document.createElement('div');
  const root = createRoot(container);
  const button = (label: string) => container.querySelector<HTMLButtonElement>(`[aria-label="${label}"]`)!;
  const input = () => container.querySelector('input')!;

  try {
    await act(async () => root.render(<Composer busy={false} onMic={jest.fn()} onPlus={jest.fn()} onSend={onSend} />));
    await act(async () => button('Голосовой ввод').click());
    expect(start).toHaveBeenCalledTimes(1);
    expect(active).toMatchObject({ lang: 'ru-RU', interimResults: true });
    expect(active).not.toHaveProperty('processLocally');

    await act(async () => active?.onresult?.({ results: [[{ transcript: 'покажи' }]] }));
    expect(input().value).toBe('покажи');
    await act(async () => active?.onresult?.({ results: [[{ transcript: 'покажи баланс' }]] }));
    expect(input().value).toBe('покажи баланс');
    expect(onSend).not.toHaveBeenCalled();
    await act(async () => button('Готово').click());
    await act(async () => button('Отправить').click());
    expect(onSend).toHaveBeenCalledWith('покажи баланс');
  } finally {
    await act(async () => root.unmount());
    jest.restoreAllMocks();
    dom.window.close();
  }
});

const PlatformGlobals = globalThis as typeof globalThis & Record<string, unknown>;
for (const name of ['IS_REACT_ACT_ENVIRONMENT', 'document', 'isSecureContext', 'SpeechRecognition', 'webkitSpeechRecognition']) {
  PlatformGlobals[name] ??= false;
}
