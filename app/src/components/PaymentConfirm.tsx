import { Ionicons } from '@expo/vector-icons';
import { BlurView } from 'expo-blur';
import * as Haptics from 'expo-haptics';
import { useEffect } from 'react';
import { Modal, Platform, Pressable, ScrollView, StyleSheet, Text, TextInput, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import type { BankDocument } from '../api/types';
import type { ConfirmationState } from '../lib/confirmation';
import { formatBYN, formatDate } from '../lib/format';
import { useLayout } from '../lib/useLayout';
import { colors, fonts, radii, typography } from '../theme';
import { Button } from './Button';
import { ChamferCard } from './ChamferCard';
import { SectionLabel, Tag } from './Labels';

interface Props {
  state: ConfirmationState;
  document: BankDocument | null;
  onRequestCode: () => void;
  onChoosePartial: () => void;
  onRefreshRisk: () => void;
  onOtpChange: (value: string) => void;
  onConfirm: () => void;
  onCancel: () => void;
  onClose: () => void;
}

const haptic = (fn: () => Promise<void>) => {
  if (Platform.OS !== 'web') fn().catch(() => undefined);
};

/**
 * Черновик платежа: пользователь видит реквизиты, даёт согласие на отправку кода,
 * вводит код подтверждения и только после этого подписывает платёж.
 * Сам код и токен подтверждения в интерфейсе нигде не отображаются.
 */
export function PaymentConfirm({ state, document, onRequestCode, onChoosePartial, onRefreshRisk, onOtpChange, onConfirm, onCancel, onClose }: Props) {
  const { wide } = useLayout();
  const insets = useSafeAreaInsets();

  useEffect(() => {
    if (state.phase === 'awaiting') haptic(() => Haptics.notificationAsync(Haptics.NotificationFeedbackType.Warning));
    if (state.phase === 'executed') haptic(() => Haptics.notificationAsync(Haptics.NotificationFeedbackType.Success));
    if (state.phase === 'failed') haptic(() => Haptics.notificationAsync(Haptics.NotificationFeedbackType.Error));
  }, [state.phase]);

  if (state.phase === 'idle') return null;
  const p = state.payment;
  const submitting = state.phase === 'submitting';
  const blocked = (p.risk?.shortfall ?? 0) > 0;
  const canSplit = p.risk?.partial_available ?? (!p.invoices?.length && (p.risk?.can_pay_now ?? 0) > 0);
  const showCodeInput = !blocked && (state.phase === 'code_sent' || (state.phase === 'failed' && state.action === 'confirm'));
  const done = state.phase === 'executed' || state.phase === 'cancelled' || (state.phase === 'failed' && !state.canRetry);

  const status = {
    awaiting: { label: 'Черновик', tone: 'accent' as const },
    code_sent: { label: 'Код отправлен', tone: 'accent' as const },
    submitting: { label: 'Обрабатываю…', tone: 'accent' as const },
    executed: { label: 'Исполнен', tone: 'success' as const },
    cancelled: { label: 'Отменён', tone: 'muted' as const },
    failed: { label: 'Ошибка', tone: 'danger' as const },
  }[state.phase];

  const card = (
    <ChamferCard>
      <View style={styles.head}>
        <SectionLabel>{document ? `Документ ${document.number}` : `Платёж #${p.id}`}</SectionLabel>
        <Tag label={status.label} tone={status.tone} />
      </View>
      <Text style={styles.amount} accessibilityLabel={`Сумма ${formatBYN(p.amount)}`}>{formatBYN(p.amount)}</Text>

      {p.salary_items?.length ? (
        <View style={styles.channelBox}>
          <SectionLabel>Зарплаты под одной подписью</SectionLabel>
          {p.salary_items.map(({ counterparty, amount }) => (
            <View key={counterparty.id}>
              <Row label={counterparty.name} value={formatBYN(amount)} strong />
              <Row label="Счёт" value={counterparty.iban} small />
            </View>
          ))}
        </View>
      ) : p.invoices?.length ? (
        <View style={styles.channelBox}>
          <SectionLabel>Счета под одной подписью</SectionLabel>
          {p.invoices.map((item) => (
            <View key={item.id}>
              <Row label={item.counterparty.name} value={formatBYN(item.amount)} strong />
              <Row label="УНП / счёт" value={item.counterparty.unp + ' · ' + item.counterparty.iban} small />
              <Text style={[typography.small, { color: colors.textMuted }]}>{item.number} · {item.purpose}</Text>
            </View>
          ))}
        </View>
      ) : (
        <>
          <Row label="Получатель" value={p.counterparty.name} />
          <Row label="УНП / счёт" value={p.counterparty.unp + ' · ' + p.counterparty.iban} small />
        </>
      )}
      <Row label="Назначение" value={p.purpose} />
      {document?.status && <Row label="Статус документа" value={document.status} />}
      {p.tax_period && <Row label="Налоговый период" value={p.tax_period} />}
      <View style={styles.sep} />
      {p.balance_before != null ? (
        <>
          <Row label="Баланс до списания" value={formatBYN(p.balance_before)} />
          <Row label="Баланс после списания" value={formatBYN(p.balance_after)} strong />
        </>
      ) : (
        <>
          <Row label="Баланс сейчас" value={formatBYN(p.balance_now)} />
          {!['executed', 'cancelled', 'failed'].includes(p.status) && (
            <Row label="Баланс после списания" value={formatBYN(p.balance_after)} strong />
          )}
        </>
      )}

      {!done && !!p.counterparty_checks?.length && (
        <View style={styles.channelBox}>
          <SectionLabel>Проверка получателей</SectionLabel>
          {p.counterparty_checks.map((item) => (
            <View key={item.warning} accessibilityRole={item.status === 'high' ? 'alert' : undefined}>
              <Text style={[typography.small, { color: item.status === 'high' ? colors.warning : colors.text }]}>{item.warning}</Text>
              <Text style={[typography.small, { color: colors.textMuted }]}>{item.source}</Text>
            </View>
          ))}
        </View>
      )}
      {p.risk && p.risk.shortfall > 0 && !done && (
        <View style={styles.channelBox} accessibilityRole="alert">
          <Text style={[typography.body, { color: colors.warning }]}>Оплата полной суммы заблокирована</Text>
          <Row label={`Плановые расходы · ${p.risk.horizon_days} дней`} value={formatBYN(p.risk.planned_outflows)} />
          <Row label="Налог / в резерве" value={`${formatBYN(p.risk.tax_due)} / ${formatBYN(p.risk.tax_reserved)}`} />
          <Row label="Дефицит после платежа" value={formatBYN(p.risk.shortfall)} strong />
          {p.invoices?.length ? (
            <Text style={[typography.small, { color: colors.text }]}>Сократите набор счетов или отложите оплату.</Text>
          ) : canSplit ? (
            <Text style={[typography.small, { color: colors.text }]}>
              Можно оплатить сейчас {formatBYN(p.risk.can_pay_now)}. Остаток {formatBYN(p.risk.remaining)}.
            </Text>
          ) : (
            <Text style={[typography.small, { color: colors.text }]}>По текущим данным лучше отложить оплату.</Text>
          )}
          <Text style={[typography.small, { color: colors.textMuted }]}>
            {p.risk.deferred_date
              ? `Ориентир для остатка — ${formatDate(p.risk.deferred_date)}, после поступления выручки.`
              : 'Дату оплаты остатка уточните после поступления выручки.'}
          </Text>
          {canSplit && (
            <Button label="Подготовить частичную оплату" variant="secondary"
              disabled={submitting} onPress={onChoosePartial} />
          )}
          <Button label="Пересчитать по балансу" variant="secondary" icon="refresh-outline"
            disabled={submitting} onPress={onRefreshRisk} />
        </View>
      )}
      {!!p.deferred_amount && (
        <View style={styles.channelBox}>
          <Row label="Останется оплатить отдельно" value={formatBYN(p.deferred_amount)} />
          {p.deferred_date && <Row label="Ориентировочная дата" value={formatDate(p.deferred_date)} />}
        </View>
      )}

      {state.phase !== 'executed' && state.phase !== 'cancelled' && (
        <View style={styles.notice}>
          <Ionicons name="lock-closed-outline" size={15} color={colors.petalRouge} />
          <Text style={[typography.small, { color: colors.textMuted, flex: 1 }]}>
            Деньги не списаны. Подпись возможна только после вашего согласия и кода подтверждения.
          </Text>
        </View>
      )}

      {(state.phase === 'code_sent' || (state.phase === 'failed' && state.channels.length > 0)) && (
        <View style={styles.channelBox}>
          <Text style={[typography.small, { color: colors.text }]}>Код отправлен: {state.channels.map((channel) => channel === 'sms' ? 'SMS' : channel).join(', ') || 'на ваш канал'}</Text>
          {state.recipients.map((r) => (
            <Text key={r} style={[typography.small, { color: colors.textFaint }]}>Получатель: {r}</Text>
          ))}
          {state.expiresInSeconds > 0 && (
            <Text style={[typography.small, { color: colors.textFaint }]}>Действует {state.expiresInSeconds} с. Код в приложении не показываем.</Text>
          )}
        </View>
      )}

      {showCodeInput && !done && (
        <View style={styles.codeWrap}>
          <Text style={styles.codeLabel}>Код подтверждения</Text>
          <TextInput
            style={styles.codeInput}
            value={state.otp}
            onChangeText={onOtpChange}
            keyboardType="number-pad"
            maxLength={6}
            secureTextEntry
            placeholder="••••••"
            placeholderTextColor={colors.textFaint}
            accessibilityLabel="Код подтверждения из шести цифр"
            accessibilityHint="Код приходит по настроенному каналу"
          />
        </View>
      )}

      {state.phase === 'failed' && (
        <View style={styles.error} accessibilityRole="alert">
          <Ionicons name="alert-circle" size={18} color={colors.danger} />
          <Text style={[typography.small, { color: colors.text, flex: 1 }]}>{state.error}</Text>
        </View>
      )}
      {state.phase === 'executed' && (
        <Text style={[typography.small, { color: colors.success }]}>Операция исполнена. Чек решения сохранён в чате и журнале.</Text>
      )}

      <View style={[styles.actions, wide && { flexDirection: 'row-reverse' }]}>
        {done ? (
          <Button label="Закрыть" variant="secondary" onPress={onClose} style={styles.btn} />
        ) : (
          <>
            {!blocked && (showCodeInput ? (
              <Button
                label="Подписать"
                icon="checkmark"
                onPress={onConfirm}
                loading={submitting}
                disabled={submitting || !/^\d{6}$/.test(state.otp)}
                style={styles.btn}
                accessibilityHint="Отправить документ в банк после ввода кода"
              />
            ) : (
              <Button
                label="Отправить код"
                icon="mail-outline"
                onPress={onRequestCode}
                loading={submitting && state.action === 'send_code'}
                disabled={submitting}
                style={styles.btn}
                accessibilityHint="Отправить код по настроенному каналу"
              />
            ))}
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
      {state.phase === 'code_sent' && !blocked && !submitting && (
        <Pressable onPress={onRequestCode} accessibilityRole="button" style={styles.resend}>
          <Text style={[typography.small, { color: colors.petalRouge }]}>Отправить код ещё раз</Text>
        </Pressable>
      )}
      <Text style={styles.note}>
        У агента нет инструментов отправки кода и подписания — это действие всегда выполняете только вы.
      </Text>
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
          accessibilityLabel="Черновик платежа"
        >
          {!wide && <View style={styles.grabber} />}
          <ScrollView bounces={false} contentContainerStyle={{ flexGrow: 0 }} keyboardShouldPersistTaps="handled">{card}</ScrollView>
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
  notice: { flexDirection: 'row', gap: 8, alignItems: 'flex-start', marginTop: 12, padding: 10, borderRadius: radii.sm,
            borderWidth: 1, borderColor: 'rgba(255,112,153,0.35)', backgroundColor: 'rgba(255,112,153,0.06)' },
  channelBox: { marginTop: 10, padding: 10, borderRadius: radii.sm, backgroundColor: 'rgba(255,255,255,0.04)', gap: 2 },
  codeWrap: { marginTop: 12 },
  codeLabel: { ...typography.small, color: colors.textMuted, marginBottom: 6 },
  codeInput: { borderRadius: radii.md, borderWidth: 1, borderColor: colors.borderStrong, backgroundColor: 'rgba(255,255,255,0.04)',
               color: colors.text, fontFamily: fonts.bold, fontSize: 22, letterSpacing: 8, paddingHorizontal: 14, paddingVertical: 10 },
  error: { flexDirection: 'row', gap: 8, alignItems: 'center', marginTop: 12, padding: 10, borderRadius: radii.sm, borderWidth: 1, borderColor: colors.danger },
  actions: { gap: 10, marginTop: 18 },
  btn: { flex: 1 },
  resend: { alignSelf: 'center', paddingVertical: 10 },
  note: { ...typography.small, fontSize: 12, color: colors.textFaint, marginTop: 12, textAlign: 'center' },
});
