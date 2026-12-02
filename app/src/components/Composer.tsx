import { Ionicons } from '@expo/vector-icons';
import { useEffect, useRef, useState, type ComponentRef } from 'react';
import { Keyboard, Platform, Pressable, StyleSheet, TextInput, View } from 'react-native';

import { useNativeDictation } from '../lib/useNativeDictation';
import { colors, fonts, radii } from '../theme';

interface Dictation {
  lang: string;
  continuous: boolean;
  interimResults: boolean;
  processLocally?: boolean;
  onresult: ((event: { results: ArrayLike<ArrayLike<{ transcript: string }>> }) => void) | null;
  onerror: ((event: { error: string }) => void) | null;
  onend: (() => void) | null;
  start(): void;
  stop(): void;
  abort(): void;
}

interface LocalRecognition {
  new (): Dictation;
  available?: (options: { langs: string[]; processLocally: true }) => Promise<string>;
  install?: (options: { langs: string[]; processLocally: true }) => Promise<boolean>;
}

interface Props {
  onSend: (text: string) => void;
  onPlus: () => void;
  onMic: (message: string) => void;
  busy: boolean;
}

/** Поле ввода как в макете: «+» слева, микрофон и круглая кнопка отправки справа. */
export function Composer({ onSend, onPlus, onMic, busy }: Props) {
  const [text, setText] = useState('');
  const inputRef = useRef<ComponentRef<typeof TextInput>>(null);
  const recognition = useRef<Dictation | null>(null);
  const installing = useRef(false);
  const useBrowserService = useRef(false);
  const [webListening, setListening] = useState(false);
  const nativeDictation = useNativeDictation(
    (spoken) => setText((previous) => previous.trim() ? `${previous.trim()} ${spoken}` : spoken),
    onMic,
  );
  const listening = nativeDictation?.listening ?? webListening;
  const transcribing = nativeDictation?.working ?? false;

  useEffect(() => () => {
    const active = recognition.current;
    if (!active) return;
    recognition.current = null;
    active.abort();
  }, []);

  const toggleMic = async () => {
    if (installing.current) return;
    if (recognition.current) {
      recognition.current.stop();
      return;
    }
    if (nativeDictation) {
      if (busy && !nativeDictation.listening) return;
      Keyboard.dismiss();
      await nativeDictation.toggle();
      return;
    }
    if (busy) return;

    const browser = globalThis as typeof globalThis & {
      SpeechRecognition?: LocalRecognition;
      webkitSpeechRecognition?: LocalRecognition;
    };
    if (!browser.isSecureContext) {
      onMic('Для доступа к микрофону открой RISK через localhost или HTTPS.');
      return;
    }

    const Recognition = browser.SpeechRecognition ?? browser.webkitSpeechRecognition;
    if (!Recognition) {
      inputRef.current?.focus();
      onMic('Микрофон чата недоступен в этом браузере. На iPhone открой RISK в Safari, на Android — в Chrome.');
      return;
    }

    const active = new Recognition();
    const prefix = text.trimEnd();
    active.lang = 'ru-RU';
    const local = !useBrowserService.current && 'processLocally' in active;
    if (local) active.processLocally = true;
    active.continuous = local;
    active.interimResults = true;
    const finish = () => {
      if (recognition.current !== active) return;
      recognition.current = null;
      setListening(false);
    };
    active.onresult = ({ results }) => {
      if (recognition.current !== active) return;
      const transcript = Array.from(results, (result) => result[0].transcript.trim())
        .filter(Boolean).join(' ');
      setText([prefix, transcript].filter(Boolean).join(' '));
    };
    const offerBrowserService = () => {
      useBrowserService.current = true;
      onMic('Локальное распознавание недоступно. Нажми микрофон ещё раз, чтобы использовать службу браузера.');
    };
    active.onend = () => {
      if (recognition.current !== active) return;
      finish();
      onMic('');
    };
    active.onerror = ({ error }) => {
      if (recognition.current !== active) return;
      finish();
      if (local && ['language-not-supported', 'language-unavailable', 'service-not-allowed', 'network'].includes(error)) {
        offerBrowserService();
        return;
      }
      const messages: Record<string, string> = {
        'not-allowed': 'Доступ к микрофону запрещён. Разреши его для этой страницы в браузере.',
        'service-not-allowed': 'Распознавание заблокировано. Открой RISK в Safari на iPhone или в обычном окне Chrome на Android.',
        'audio-capture': 'Браузер не смог открыть микрофон. Проверь доступ к микрофону в настройках браузера и устройства.',
        'no-speech': 'Речь не слышна. Нажми микрофон и начни говорить.',
        'language-not-supported': 'Распознавание речи на русском недоступно в этом браузере.',
        'language-unavailable': 'Русский языковой пакет для локальной диктовки недоступен.',
        network: 'Браузер не смог запустить распознавание речи. Попробуй системную диктовку.',
      };
      onMic(error === 'aborted' ? '' : messages[error] ?? `Ошибка диктовки (${error}). Попробуй ещё раз.`);
    };
    recognition.current = active;
    setListening(true);
    onMic(local ? '' : 'Речь распознаёт служба браузера.');
    try {
      if (local && Recognition.install) {
        installing.current = true;
        onMic('Подготавливаем русский язык для диктовки…');
        const options = { langs: [active.lang], processLocally: true as const };
        const status = await Recognition.available?.(options);
        if (recognition.current !== active) return;
        const ready = status === 'available' || (status !== 'unavailable' && await Recognition.install(options));
        if (recognition.current !== active) return;
        if (!ready) {
          finish();
          offerBrowserService();
          return;
        }
        onMic('');
      }
      active.start();
    } catch {
      if (recognition.current !== active) return;
      finish();
      if (local) offerBrowserService();
      else onMic('Не удалось запустить диктовку. Проверь доступ к микрофону и настройки браузера.');
    } finally {
      installing.current = false;
    }
  };

  const canSend = text.trim().length > 0 && !busy && !listening && !transcribing;
  const submit = () => {
    if (!canSend) return;
    onSend(text);
    setText('');
  };
  return (
    <View style={styles.wrap}>
      <IconButton icon="add" label="Примеры запросов" onPress={onPlus} />
      <TextInput
        ref={inputRef}
        style={styles.input}
        value={text}
        onChangeText={setText}
        placeholder="Спросите что угодно"
        placeholderTextColor={colors.textFaint}
        onSubmitEditing={submit}
        returnKeyType="send"
        submitBehavior="submit"
        multiline={false}
        editable={!busy && !listening && !transcribing}
        accessibilityLabel="Сообщение агенту"
      />
      <IconButton
        icon={listening ? 'stop-circle-outline' : 'mic-outline'}
        label={listening ? 'Готово' : 'Голосовой ввод'}
        onPress={toggleMic}
      />
      <Pressable
        onPress={submit}
        disabled={!canSend}
        accessibilityRole="button"
        accessibilityLabel="Отправить"
        accessibilityState={{ disabled: !canSend, busy }}
        style={(state) => {
          const { focused } = state as typeof state & { focused?: boolean };
          return [styles.send, !canSend && styles.sendOff, focused && styles.focus];
        }}
      >
        <Ionicons name={busy ? 'ellipsis-horizontal' : 'arrow-up'} size={20} color={colors.text} />
      </Pressable>
    </View>
  );
}

function IconButton({ icon, label, onPress }: { icon: keyof typeof Ionicons.glyphMap; label: string; onPress: () => void }) {
  return (
    <Pressable
      onPress={onPress}
      accessibilityRole="button"
      accessibilityLabel={label}
      hitSlop={8}
      style={(state) => {
        const { focused, hovered } = state as typeof state & { focused?: boolean; hovered?: boolean };
        return [styles.icon, hovered && { backgroundColor: 'rgba(255,255,255,0.06)' }, focused && styles.focus];
      }}
    >
      <Ionicons name={icon} size={22} color={colors.textMuted} />
    </Pressable>
  );
}

const styles = StyleSheet.create({
  wrap: {
    flexDirection: 'row', alignItems: 'center', gap: 4, paddingLeft: 6, paddingRight: 6, minHeight: 56,
    borderRadius: radii.pill, borderWidth: 1, borderColor: 'rgba(255,255,255,0.14)', backgroundColor: 'rgba(30, 21, 32, 0.92)',
  },
  input: {
    flex: 1, fontFamily: fonts.medium, fontSize: 16, color: colors.text, paddingVertical: 12, paddingHorizontal: 6,
    ...(Platform.OS === 'web' ? ({ outlineStyle: 'none' } as object) : {}),
  },
  icon: { width: 40, height: 40, borderRadius: 20, alignItems: 'center', justifyContent: 'center' },
  send: { width: 42, height: 42, borderRadius: 21, alignItems: 'center', justifyContent: 'center', backgroundColor: colors.primaryButton },
  sendOff: { backgroundColor: colors.vintageGrape },
  focus: { outlineColor: colors.petalRouge, outlineWidth: 2, outlineStyle: 'solid' } as object,
});
