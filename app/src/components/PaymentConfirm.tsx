import { Ionicons } from '@expo/vector-icons';
import { BlurView } from 'expo-blur';
import * as Haptics from 'expo-haptics';
import { useEffect } from 'react';
import { Modal, Platform, Pressable, ScrollView, StyleSheet, Text, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { isSheetOpen, type ConfirmationState } from '../lib/confirmation';
import { formatBYN } from '../lib/format';
import { useLayout } from '../lib/useLayout';
import { colors, fonts, radii, typography } from '../theme';
import { Button } from './Button';
import { ChamferCard } from './ChamferCard';
import { SectionLabel, Tag } from './Labels';

interface Props {
  state: ConfirmationState;
  onConfirm: () => void;
  onCancel: () => void;
  onClose: () => void;
}

const haptic = (fn: () => Promise<void>) => {
  if (Platform.OS !== 'web') fn().catch(() => undefined);
};

/**
 * Подтверждение платежа: на телефоне — bottom sheet с haptics, на широком экране/вебе — модальное окно.
 * Кнопка «Подтвердить» вызывает отдельный эндпоинт банка; у агента такой возможности нет.
 */
export function PaymentConfirm({ state, onConfirm, onCancel, onClose }: Props) {
  const { wide } = useLayout();
  const insets = useSafeAreaInsets();
  const open = isSheetOpen(state);

  useEffect(() => {
    if (state.phase === 'awaiting') haptic(() => Haptics.notificationAsync(Haptics.NotificationFeedbackType.Warning));
    if (state.phase === 'executed') haptic(() => Haptics.notificationAsync(Haptics.NotificationFeedbackType.Success));
    if (state.phase === 'failed') haptic(() => Haptics.notificationAsync(Haptics.NotificationFeedbackType.Error));
  }, [state.phase]);

  if (!open || state.phase === 'idle') return null;
  const p = state.payment;
  const submitting = state.phase === 'submitting';
  const done = state.phase === 'executed' || state.phase === 'cancelled' || (state.phase === 'failed' && !state.canRetry);

  const status = {
    awaiting: { label: 'Ожидает подтверждения', tone: 'accent' as const },
    submitting: { label: 'Обрабатываю…', tone: 'accent' as const },
    executed: { label: 'Исполнен', tone: 'success' as const },
    cancelled: { label: 'Отменён', tone: 'muted' as const },
    failed: { label: 'Ошибка', tone: 'danger' as const },
  }[state.phase];

  const card = (
    <ChamferCard>
      <View style={styles.head}>
        <SectionLabel>{`Платёж #${p.id}`}</SectionLabel>
        <Tag label={status.label} tone={status.tone} />
      </View>
      <Text style={styles.amount} accessibilityLabel={`Сумма ${formatBYN(p.amount)}`}>{formatBYN(p.amount)}</Text>

      <Row label="Получатель" value={p.counterparty.name} />
      <Row label="УНП / счёт" value={`${p.counterparty.unp} · ${p.counterparty.iban}`} small />
      <Row label="Назначение" value={p.purpose} />
      {p.tax_period && <Row label="Налоговый период" value={p.tax_period} />}
      <View style={styles.sep} />
      <Row label="Баланс сейчас" value={formatBYN(p.balance_now)} />
      <Row
        label={state.phase === 'executed' ? 'Баланс после списания' : 'Баланс после'}
        value={formatBYN(p.balance_after)}
        strong
      />

      {state.phase === 'failed' && (
        <View style={styles.error} accessibilityRole="alert">
          <Ionicons name="alert-circle" size={18} color={colors.danger} />
          <Text style={[typography.small, { color: colors.text, flex: 1 }]}>{state.error}</Text>
        </View>
      )}
      {state.phase === 'executed' && (
        <Text style={[typography.small, { color: colors.success }]}>Деньги списаны. Агент сейчас отчитается в чате.</Text>
      )}

      <View style={[styles.actions, wide && { flexDirection: 'row-reverse' }]}>
        {done ? (
          <Button label="Закрыть" variant="secondary" onPress={onClose} style={styles.btn} />
        ) : (
          <>
            <Button
              label="Подтвердить"
              icon="checkmark"
              onPress={onConfirm}
              loading={submitting && state.action === 'confirm'}
              disabled={submitting}
              style={styles.btn}
              accessibilityHint="Списать деньги и исполнить платёж"
            />
            <Button
              label="Отменить"
              variant="danger"
              onPress={onCancel}
              loading={submitting && state.action === 'cancel'}
              disabled={submitting}
              style={styles.btn}
            />
          </>
        )}
      </View>
      <Text style={styles.note}>Списание происходит только после вашего нажатия «Подтвердить».</Text>
    </ChamferCard>
  );

  return (
    <Modal transparent visible animationType={wide ? 'fade' : 'slide'} onRequestClose={submitting ? undefined : onClose}>
      <View style={[styles.backdrop, wide ? styles.center : styles.bottom]}>
        {Platform.OS !== 'android' ? (
          <BlurView intensity={25} tint="dark" style={StyleSheet.absoluteFill} />
        ) : null}
        <Pressable style={StyleSheet.absoluteFill} onPress={done ? onClose : undefined} accessibilityElementsHidden />
        <View
          style={[wide ? styles.dialog : [styles.sheet, { paddingBottom: insets.bottom + 16 }]]}
          accessibilityViewIsModal
          accessibilityLabel="Подтверждение платежа"
        >
          {!wide && <View style={styles.grabber} />}
          <ScrollView bounces={false} contentContainerStyle={{ flexGrow: 0 }}>{card}</ScrollView>
        </View>
      </View>
    </Modal>
  );
}

function Row({ label, value, strong, small }: { label: string; value: string; strong?: boolean; small?: boolean }) {
  return (
    <View style={styles.row}>
      <Text style={styles.rowLabel}>{label}</Text>
      <Text style={[styles.rowValue, strong && styles.rowStrong, small && { fontSize: 12 }]} selectable>{value}</Text>
    </View>
  );
}

const styles = StyleSheet.create({
  backdrop: { flex: 1, backgroundColor: 'rgba(8, 5, 10, 0.72)' },
  center: { alignItems: 'center', justifyContent: 'center', padding: 24 },
  bottom: { justifyContent: 'flex-end' },
  dialog: { width: '100%', maxWidth: 520, backgroundColor: colors.bg, borderRadius: 4 },
  sheet: {
    backgroundColor: colors.bg, borderTopLeftRadius: radii.lg, borderTopRightRadius: radii.lg, paddingTop: 10,
    paddingHorizontal: 12, maxHeight: '92%', borderTopWidth: 1, borderColor: colors.borderStrong,
  },
  grabber: { alignSelf: 'center', width: 44, height: 4, borderRadius: 2, backgroundColor: colors.vintageGrape, marginBottom: 10 },
  head: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', gap: 8, flexWrap: 'wrap' },
  amount: { fontFamily: fonts.extrabold, fontSize: 40, lineHeight: 46, color: colors.text, marginVertical: 14, letterSpacing: -1 },
  row: { flexDirection: 'row', justifyContent: 'space-between', gap: 16, paddingVertical: 6 },
  rowLabel: { ...typography.small, color: colors.textMuted, flexShrink: 0 },
  rowValue: { fontFamily: fonts.semibold, fontSize: 14, color: colors.text, flex: 1, textAlign: 'right' },
  rowStrong: { fontFamily: fonts.extrabold, fontSize: 16 },
  sep: { height: 1, backgroundColor: colors.border, marginVertical: 8 },
  error: { flexDirection: 'row', gap: 8, alignItems: 'center', marginTop: 12, padding: 10, borderRadius: radii.sm, borderWidth: 1, borderColor: colors.danger },
  actions: { gap: 10, marginTop: 18 },
  btn: { flex: 1 },
  note: { ...typography.small, fontSize: 12, color: colors.textFaint, marginTop: 12, textAlign: 'center' },
});
