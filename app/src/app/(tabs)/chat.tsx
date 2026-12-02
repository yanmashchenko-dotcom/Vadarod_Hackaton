import { Ionicons } from '@expo/vector-icons';
import { router } from 'expo-router';
import { useEffect, useRef, useState, type ComponentRef } from 'react';
import { KeyboardAvoidingView, Modal, Platform, Pressable, ScrollView, StyleSheet, Text, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { api } from '../../api/client';
import { Button } from '../../components/Button';
import { Composer } from '../../components/Composer';
import { GlowBackground } from '../../components/GlowBackground';
import { Greeting } from '../../components/Greeting';
import { SectionLabel } from '../../components/Labels';
import { MessageItem } from '../../components/MessageItem';
import { PaymentConfirm } from '../../components/PaymentConfirm';
import { DEMO_PROMPTS } from '../../lib/demo';
import { useApi } from '../../lib/useApi';
import { useLayout } from '../../lib/useLayout';
import { useChat } from '../../store/chat';
import { colors, fonts, radii, spacing, typography } from '../../theme';

export default function ChatScreen() {
  const { wide } = useLayout();
  const insets = useSafeAreaInsets();
  const {
    messages, busy, send, confirmation, document, choosePartial, refreshPaymentRisk, history, historyReady, historyUnavailable, openChat,
    requestCode, setOtp, confirmPayment, cancelPayment, dismissConfirmation, reset,
  } = useChat();
  const meta = useApi(() => api.meta(), []);
  const [historyOpen, setHistoryOpen] = useState(false);
  const [composerVersion, setComposerVersion] = useState(0);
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
  const lastUserText = [...messages].reverse().find((m) => m.role === 'user')?.text;

  const activeChatId = messages.find((message) => message.role === 'user')?.id;
  const canSwitch = historyReady && !busy && confirmation.phase !== 'submitting';
  const switchChat = (id?: string) => {
    if (!canSwitch) return;
    if (id) openChat(id);
    else reset();
    setComposerVersion((version) => version + 1);
    setHint(null);
    setHistoryOpen(false);
  };

  const chatColumn = (
    <View style={[styles.chatColumn, wide && { maxWidth: 780 }]}>
      <View style={[styles.topBar, { paddingTop: insets.top + 6 }]}>
        <IconBtn icon="menu-outline" label="История чатов" onPress={() => setHistoryOpen(true)} />
        <IconBtn icon="person-circle-outline" label="Личный кабинет" onPress={() => router.push('/profile')} />
      </View>

      {meta.error && (
        <Pressable style={styles.banner} onPress={meta.reload} accessibilityRole="alert">
          <Ionicons name="cloud-offline-outline" size={18} color={colors.danger} />
          <Text style={[typography.small, { color: colors.text, flex: 1 }]}>{meta.error} Нажмите, чтобы повторить.</Text>
        </Pressable>
      )}
      {meta.data && !meta.data.llm_configured && (
        <View style={styles.bannerWarn}>
          <Ionicons name="key-outline" size={16} color={colors.warning} />
          <Text style={[typography.small, { color: colors.text, flex: 1 }]}>RISK не видит настроенную модель. Проверьте конфигурацию backend.</Text>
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
              onRetry={lastUserText ? () => send(lastUserText) : undefined}
            />
          ))}
        </ScrollView>
      )}

      <View style={[styles.composerWrap, { paddingBottom: wide ? spacing.lg : spacing.sm }]}>
        {hint ? <Text style={styles.hint} accessibilityLiveRegion="polite">{hint}</Text> : null}
        <Composer
          key={composerVersion}
          busy={busy || !historyReady}
          onSend={send}
          onPlus={() => setSuggestOpen(true)}
          onMic={setHint}
        />
        <Text style={styles.disclaimer}>{disclaimer}</Text>
      </View>
    </View>
  );

  return (
    <View style={styles.root}>
      <GlowBackground />
      <KeyboardAvoidingView style={{ flex: 1 }} behavior={Platform.OS === 'ios' ? 'padding' : undefined}>
        <View style={styles.chatFrame}>{chatColumn}</View>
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

      <Modal transparent visible={historyOpen} animationType="fade" onRequestClose={() => setHistoryOpen(false)}>
        <View style={styles.historyOverlay}>
          <Pressable style={StyleSheet.absoluteFill} onPress={() => setHistoryOpen(false)} accessibilityRole="button" accessibilityLabel="Закрыть панель" />
          <View
            accessibilityViewIsModal
            style={[styles.historyPanel, { paddingTop: insets.top + spacing.md, paddingBottom: Math.max(insets.bottom, spacing.md) }]}
          >
            <View style={styles.panelHeader}>
              <Text style={styles.panelTitle} accessibilityRole="header">История чатов</Text>
              <IconBtn icon="close-outline" label="Закрыть" onPress={() => setHistoryOpen(false)} />
            </View>
            <Button label="Новый чат" icon="add-outline" disabled={!canSwitch} onPress={() => switchChat()} />
            {historyUnavailable && <Text style={styles.secondary}>Не удалось сохранить или загрузить локальную историю.</Text>}
            <ScrollView style={styles.historyList} keyboardShouldPersistTaps="handled">
              {history.map((item) => (
                <Pressable
                  key={item.id}
                  style={[styles.historyItem, item.id === activeChatId && styles.activeHistoryItem]}
                  onPress={() => switchChat(item.id)}
                  disabled={!canSwitch}
                  accessibilityRole="button"
                  accessibilityState={{ selected: item.id === activeChatId, disabled: !canSwitch }}
                >
                  <Text style={styles.panelText} numberOfLines={2}>{item.title}</Text>
                </Pressable>
              ))}
              {historyReady && history.length === 0 && <Text style={styles.secondary}>История пока пуста</Text>}
            </ScrollView>
          </View>
        </View>
      </Modal>

      <PaymentConfirm
        state={confirmation}
        document={document}
        onRequestCode={requestCode}
        onChoosePartial={choosePartial}
        onRefreshRisk={refreshPaymentRisk}
        onOtpChange={setOtp}
        onConfirm={confirmPayment}
        onCancel={cancelPayment}
        onClose={dismissConfirmation}
      />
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
  chatFrame: { flex: 1, alignItems: 'center' },
  chatColumn: { flex: 1, width: '100%' },
  topBar: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', paddingHorizontal: spacing.md, paddingBottom: 4 },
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
  sheetBackdrop: { flex: 1, justifyContent: 'flex-end', backgroundColor: 'rgba(8,5,10,0.7)' },
  suggestSheet: { backgroundColor: colors.bg, borderTopLeftRadius: radii.lg, borderTopRightRadius: radii.lg, padding: spacing.lg, gap: 6, borderTopWidth: 1, borderColor: colors.borderStrong, width: '100%', maxWidth: 640, alignSelf: 'center' },
  historyOverlay: { flex: 1, backgroundColor: 'rgba(8,5,10,0.7)' },
  historyPanel: { width: '84%', maxWidth: 360, height: '100%', backgroundColor: colors.bg, borderWidth: 1, borderColor: colors.borderStrong, borderTopRightRadius: radii.lg, borderBottomRightRadius: radii.lg, padding: spacing.md, gap: 12 },
  panelHeader: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between' },
  panelTitle: { ...typography.title, color: colors.text, flexShrink: 1 },
  panelText: { ...typography.body, color: colors.text },
  secondary: { ...typography.small, color: colors.textMuted },
  historyList: { flex: 1 },
  historyItem: { minHeight: 48, justifyContent: 'center', padding: 10, borderRadius: radii.md, marginBottom: 4 },
  activeHistoryItem: { backgroundColor: colors.surfaceRaised },
  suggestItem: { flexDirection: 'row', alignItems: 'center', gap: 10, paddingVertical: 12, borderBottomWidth: 1, borderBottomColor: colors.border },
});
