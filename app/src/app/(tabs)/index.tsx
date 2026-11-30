import { Ionicons } from '@expo/vector-icons';
import { useEffect, useRef, useState, type ComponentRef } from 'react';
import { KeyboardAvoidingView, Modal, Platform, Pressable, ScrollView, StyleSheet, Text, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { api } from '../../api/client';
import { AgentSteps } from '../../components/AgentSteps';
import { Composer } from '../../components/Composer';
import { GlowBackground } from '../../components/GlowBackground';
import { Greeting } from '../../components/Greeting';
import { SectionLabel } from '../../components/Labels';
import { MessageItem } from '../../components/MessageItem';
import { PaymentConfirm } from '../../components/PaymentConfirm';
import { StarLogo } from '../../components/StarLogo';
import { DEMO_PROMPTS } from '../../lib/demo';
import type { AssistantMessage } from '../../lib/steps';
import { useApi } from '../../lib/useApi';
import { useLayout } from '../../lib/useLayout';
import { useChat } from '../../store/chat';
import { colors, fonts, radii, spacing, typography } from '../../theme';

export default function ChatScreen() {
  const { wide } = useLayout();
  const insets = useSafeAreaInsets();
  const { messages, busy, send, selectedMessageId, selectMessage, confirmation, confirmPayment, cancelPayment, dismissConfirmation, reset } = useChat();
  const meta = useApi(() => api.meta(), []);
  const [suggestOpen, setSuggestOpen] = useState(false);
  const [hint, setHint] = useState<string | null>(null);
  const scrollRef = useRef<ComponentRef<typeof ScrollView>>(null);

  useEffect(() => {
    const t = setTimeout(() => scrollRef.current?.scrollToEnd({ animated: true }), 50);
    return () => clearTimeout(t);
  }, [messages]);

  useEffect(() => {
    if (!hint) return;
    const t = setTimeout(() => setHint(null), 2600);
    return () => clearTimeout(t);
  }, [hint]);

  const ownerName = meta.data?.owner_name ?? '';
  const disclaimer = meta.data?.disclaimer ?? 'Расчёт — подсказка, не юридическая консультация.';
  const assistants = messages.filter((m): m is AssistantMessage => m.role === 'assistant');
  const selected = assistants.find((m) => m.id === selectedMessageId) ?? assistants[assistants.length - 1];
  const lastUserText = [...messages].reverse().find((m) => m.role === 'user')?.text;

  const chatColumn = (
    <View style={[styles.chatColumn, wide && { maxWidth: 780 }]}>
      {!wide && (
        <View style={[styles.topBar, { paddingTop: insets.top + 6 }]}>
          <IconBtn icon="menu-outline" label="Меню: новый диалог" onPress={() => { reset(); setHint('Начат новый диалог'); }} />
          <IconBtn icon="person-circle-outline" label={`Профиль: ${ownerName || 'ИП'}`} onPress={() => setHint(ownerName ? `ИП ${ownerName}` : 'Профиль ИП')} />
        </View>
      )}

      {meta.error && (
        <Pressable style={styles.banner} onPress={meta.reload} accessibilityRole="alert">
          <Ionicons name="cloud-offline-outline" size={18} color={colors.danger} />
          <Text style={[typography.small, { color: colors.text, flex: 1 }]}>{meta.error} Нажмите, чтобы повторить.</Text>
        </Pressable>
      )}
      {meta.data && !meta.data.llm_configured && (
        <View style={styles.bannerWarn}>
          <Ionicons name="key-outline" size={16} color={colors.warning} />
          <Text style={[typography.small, { color: colors.text, flex: 1 }]}>LLM не настроен: добавьте GEMINI_API_KEY или ANTHROPIC_API_KEY в backend/.env.</Text>
        </View>
      )}

      {messages.length === 0 ? (
        <View style={styles.empty}>
          <Greeting name={ownerName} />
          <View style={styles.chips}>
            {DEMO_PROMPTS.slice(0, 4).map((p) => (
              <Pressable key={p} style={styles.chip} onPress={() => send(p)} accessibilityRole="button" accessibilityLabel={p}>
                <Text style={styles.chipText}>{p}</Text>
              </Pressable>
            ))}
          </View>
        </View>
      ) : (
        <ScrollView ref={scrollRef} style={{ flex: 1 }} contentContainerStyle={styles.messages} keyboardShouldPersistTaps="handled">
          {messages.map((m) => (
            <MessageItem
              key={m.id}
              message={m}
              stepsInline={!wide}
              selected={m.id === selected?.id}
              onSelect={() => selectMessage(m.id)}
              onRetry={lastUserText ? () => send(lastUserText) : undefined}
            />
          ))}
        </ScrollView>
      )}

      <View style={[styles.composerWrap, { paddingBottom: wide ? spacing.lg : spacing.sm }]}>
        {hint && <Text style={styles.hint} accessibilityLiveRegion="polite">{hint}</Text>}
        <Composer
          busy={busy}
          onSend={send}
          onPlus={() => setSuggestOpen(true)}
          onMic={() => setHint('Голосовой ввод пока недоступен — напишите запрос текстом')}
        />
        <Text style={styles.disclaimer}>{disclaimer}</Text>
      </View>
    </View>
  );

  return (
    <View style={styles.root}>
      <GlowBackground />
      <KeyboardAvoidingView style={{ flex: 1 }} behavior={Platform.OS === 'ios' ? 'padding' : undefined}>
        {wide ? (
          <View style={styles.wideRow}>
            <View style={{ flex: 1, alignItems: 'center' }}>{chatColumn}</View>
            <View style={styles.sidePanel}>
              <View style={styles.sideHead}>
                <SectionLabel>Шаги агента</SectionLabel>
                {messages.length > 0 && (
                  <Pressable onPress={reset} accessibilityRole="button" accessibilityLabel="Новый диалог" style={styles.newChat}>
                    <Ionicons name="add" size={16} color={colors.textMuted} />
                    <Text style={styles.newChatText}>Новый диалог</Text>
                  </Pressable>
                )}
              </View>
              <Text style={styles.sideHint}>Какие инструменты вызваны, с какими параметрами и что вернулось. Нажмите на шаг, чтобы раскрыть.</Text>
              <ScrollView contentContainerStyle={{ paddingBottom: 24 }}>
                {selected ? (
                  <>
                    <ChainCap icon="chatbubble-ellipses-outline" label="Запрос" />
                    <AgentSteps steps={selected.steps} />
                    <ChainCap icon={selected.status === 'error' ? 'alert-circle-outline' : 'checkmark-done-outline'} label={selected.status === 'streaming' ? 'Агент работает…' : selected.status === 'error' ? 'Ошибка' : 'Ответ'} last />
                  </>
                ) : (
                  <View style={styles.sideEmpty}>
                    <StarLogo size={26} />
                    <Text style={[typography.small, { color: colors.textMuted, textAlign: 'center' }]}>Здесь появится цепочка действий агента: Запрос → инструменты → Подтверждение.</Text>
                  </View>
                )}
              </ScrollView>
            </View>
          </View>
        ) : (
          chatColumn
        )}
      </KeyboardAvoidingView>

      <Modal transparent visible={suggestOpen} animationType="fade" onRequestClose={() => setSuggestOpen(false)}>
        <Pressable style={styles.sheetBackdrop} onPress={() => setSuggestOpen(false)} accessibilityLabel="Закрыть">
          <View style={[styles.suggestSheet, { paddingBottom: insets.bottom + 16 }]}>
            <SectionLabel>Примеры запросов</SectionLabel>
            {DEMO_PROMPTS.map((p) => (
              <Pressable key={p} style={styles.suggestItem} onPress={() => { setSuggestOpen(false); void send(p); }} accessibilityRole="button">
                <Ionicons name="sparkles-outline" size={16} color={colors.petalRouge} />
                <Text style={[typography.body, { color: colors.text, flex: 1 }]}>{p}</Text>
              </Pressable>
            ))}
          </View>
        </Pressable>
      </Modal>

      <PaymentConfirm state={confirmation} onConfirm={confirmPayment} onCancel={cancelPayment} onClose={dismissConfirmation} />
    </View>
  );
}

function ChainCap({ icon, label, last }: { icon: keyof typeof Ionicons.glyphMap; label: string; last?: boolean }) {
  return (
    <View style={[styles.cap, last && { marginTop: 0 }]}>
      <View style={styles.capIcon}><Ionicons name={icon} size={16} color={colors.petalRouge} /></View>
      <Text style={styles.capText}>{label}</Text>
      {!last && <View style={styles.capLine} />}
    </View>
  );
}

function IconBtn({ icon, label, onPress }: { icon: keyof typeof Ionicons.glyphMap; label: string; onPress: () => void }) {
  return (
    <Pressable onPress={onPress} accessibilityRole="button" accessibilityLabel={label} hitSlop={10} style={styles.iconBtn}>
      <Ionicons name={icon} size={24} color={colors.textMuted} />
    </Pressable>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1, backgroundColor: colors.bg },
  wideRow: { flex: 1, flexDirection: 'row' },
  chatColumn: { flex: 1, width: '100%' },
  topBar: { flexDirection: 'row', justifyContent: 'space-between', paddingHorizontal: spacing.md, paddingBottom: 4 },
  iconBtn: { width: 40, height: 40, alignItems: 'center', justifyContent: 'center', borderRadius: 20 },
  empty: { flex: 1, justifyContent: 'center', alignItems: 'center', gap: 28, paddingHorizontal: spacing.md },
  chips: { flexDirection: 'row', flexWrap: 'wrap', justifyContent: 'center', gap: 8, maxWidth: 560 },
  chip: { paddingHorizontal: 14, paddingVertical: 9, borderRadius: radii.pill, borderWidth: 1, borderColor: 'rgba(255,255,255,0.14)', backgroundColor: 'rgba(30,21,32,0.7)' },
  chipText: { fontFamily: fonts.medium, fontSize: 13, color: colors.textMuted },
  messages: { padding: spacing.md, gap: 18, paddingBottom: 24 },
  composerWrap: { paddingHorizontal: spacing.md, paddingTop: 6, gap: 6 },
  disclaimer: { fontFamily: fonts.medium, fontSize: 11, color: colors.textFaint, textAlign: 'center' },
  hint: { ...typography.small, color: colors.petalRouge, textAlign: 'center' },
  banner: { flexDirection: 'row', gap: 8, alignItems: 'center', marginHorizontal: spacing.md, marginTop: 8, padding: 12, borderRadius: radii.md, borderWidth: 1, borderColor: colors.danger, backgroundColor: 'rgba(255,62,65,0.08)' },
  bannerWarn: { flexDirection: 'row', gap: 8, alignItems: 'center', marginHorizontal: spacing.md, marginTop: 8, padding: 10, borderRadius: radii.md, borderWidth: 1, borderColor: 'rgba(255,179,92,0.5)' },
  sidePanel: { width: 380, borderLeftWidth: 1, borderLeftColor: colors.border, backgroundColor: 'rgba(14, 11, 18, 0.6)', padding: spacing.lg, gap: 10 },
  sideHead: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center' },
  sideHint: { ...typography.small, color: colors.textFaint, marginBottom: 6 },
  sideEmpty: { alignItems: 'center', gap: 12, paddingTop: 40, paddingHorizontal: 12 },
  newChat: { flexDirection: 'row', alignItems: 'center', gap: 4, paddingHorizontal: 10, paddingVertical: 6, borderRadius: radii.pill, borderWidth: 1, borderColor: colors.border },
  newChatText: { fontFamily: fonts.semibold, fontSize: 12, color: colors.textMuted },
  cap: { flexDirection: 'row', alignItems: 'center', gap: 12, marginBottom: 0 },
  capIcon: { width: 34, height: 34, borderRadius: 17, alignItems: 'center', justifyContent: 'center', borderWidth: 1, borderColor: colors.petalRouge, backgroundColor: 'rgba(223,54,124,0.12)' },
  capText: { fontFamily: fonts.bold, fontSize: 13, color: colors.text },
  capLine: { position: 'absolute', left: 16.5, top: 34, width: 1, height: 14, backgroundColor: 'rgba(255,112,153,0.35)' },
  sheetBackdrop: { flex: 1, justifyContent: 'flex-end', backgroundColor: 'rgba(8,5,10,0.7)' },
  suggestSheet: { backgroundColor: colors.bg, borderTopLeftRadius: radii.lg, borderTopRightRadius: radii.lg, padding: spacing.lg, gap: 6, borderTopWidth: 1, borderColor: colors.borderStrong, width: '100%', maxWidth: 640, alignSelf: 'center' },
  suggestItem: { flexDirection: 'row', alignItems: 'center', gap: 10, paddingVertical: 12, borderBottomWidth: 1, borderBottomColor: colors.border },
});
