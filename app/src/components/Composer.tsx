import { Ionicons } from '@expo/vector-icons';
import { useState } from 'react';
import { Platform, Pressable, StyleSheet, TextInput, View } from 'react-native';

import { colors, fonts, radii } from '../theme';

interface Props {
  onSend: (text: string) => void;
  onPlus: () => void;
  onMic: () => void;
  busy: boolean;
}

/** Поле ввода как в макете: «+» слева, микрофон и круглая кнопка отправки справа. */
export function Composer({ onSend, onPlus, onMic, busy }: Props) {
  const [text, setText] = useState('');
  const canSend = text.trim().length > 0 && !busy;
  const submit = () => {
    if (!canSend) return;
    onSend(text);
    setText('');
  };
  return (
    <View style={styles.wrap}>
      <IconButton icon="add" label="Примеры запросов" onPress={onPlus} />
      <TextInput
        style={styles.input}
        value={text}
        onChangeText={setText}
        placeholder="Спросите что угодно"
        placeholderTextColor={colors.textFaint}
        onSubmitEditing={submit}
        returnKeyType="send"
        submitBehavior="submit"
        multiline={false}
        editable={!busy}
        accessibilityLabel="Сообщение агенту"
      />
      <IconButton icon="mic-outline" label="Голосовой ввод" onPress={onMic} />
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
