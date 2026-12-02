import { router } from 'expo-router';
import { useState } from 'react';
import { StyleSheet, Text, View } from 'react-native';

import { api } from '../../../api/client';
import { Button } from '../../../components/Button';
import { ChamferCard } from '../../../components/ChamferCard';
import { BracketLabel } from '../../../components/Labels';
import { OutlineTitle } from '../../../components/OutlineTitle';
import { Screen } from '../../../components/Screen';
import { EmptyState, ErrorState, LoadingState } from '../../../components/StateViews';
import { TransactionSummary } from '../../../components/bank/TransactionSummary';
import { exchangeRateLabel, formatDisplayAmount } from '../../../lib/displayCurrency';
import { formatBYN, formatDate } from '../../../lib/format';
import { useApi } from '../../../lib/useApi';
import { useDisplayCurrency } from '../../../store/profile';
import { useChat } from '../../../store/chat';
import { colors, radii, typography } from '../../../theme';

export default function MyBankScreen() {
  const currency = useDisplayCurrency();
  const rateLabel = exchangeRateLabel(currency);
  const balance = useApi(() => api.balance(), []);
  const recent = useApi(() => api.transactions({ limit: 3 }), []);
  const reserve = useApi(() => api.taxReserve(), []);
  const openReserveDraft = useChat((s) => s.openReserveDraft);
  const [reserveExpanded, setReserveExpanded] = useState(false);
  const remainingReserveCount = Math.max(0, (reserve.data?.length ?? 0) - 1);
  const lastDigit = remainingReserveCount % 10;
  const lastTwoDigits = remainingReserveCount % 100;
  let reserveNoun = 'предложений';
  if (lastTwoDigits < 11 || lastTwoDigits > 14) {
    if (lastDigit === 1) reserveNoun = 'предложение';
    else if (lastDigit >= 2 && lastDigit <= 4) reserveNoun = 'предложения';
  }
  const [pendingReserve, setPendingReserve] = useState<number | null>(null);
  const [reserveError, setReserveError] = useState<string | null>(null);

  async function prepareReserve(transactionId: number) {
    setPendingReserve(transactionId);
    setReserveError(null);
    try {
      await openReserveDraft(transactionId);
      router.push('/chat');
    } catch (error) {
      setReserveError(error instanceof Error ? error.message : 'Не удалось подготовить резерв.');
    } finally {
      setPendingReserve(null);
    }
  }

  return (
    <Screen
      refreshing={(balance.loading && !!balance.data) || (recent.loading && !!recent.data) || (reserve.loading && !!reserve.data)}
      onRefresh={() => { void balance.reload(); void recent.reload(); void reserve.reload(); }}
    >
      <OutlineTitle solid="Мой" outline="банк" />

      {balance.error ? (
        <ErrorState message={balance.error} onRetry={balance.reload} />
      ) : balance.data ? (
        <ChamferCard>
          <BracketLabel>{balance.data.primary.title}</BracketLabel>
          <Text style={styles.balance}>{formatDisplayAmount(balance.data.primary.balance, currency)}</Text>
          {rateLabel && (
            <Text style={styles.secondary}>{formatBYN(balance.data.primary.balance)} · {rateLabel}</Text>
          )}
          <Text style={styles.secondary} selectable>{balance.data.primary.number}</Text>
          {balance.data.accounts.filter((account) => !account.is_primary).map((account) => (
            <Text key={account.id} style={[styles.secondary, { marginTop: 6 }]}>
              {account.title} · {formatDisplayAmount(account.balance, currency)}
            </Text>
          ))}
        </ChamferCard>
      ) : (
        <LoadingState />
      )}

      {reserve.error && <ErrorState message={reserve.error} onRetry={reserve.reload} />}
      {!!reserve.data?.length && (
        <ChamferCard>
          <BracketLabel>Налоговая копилка</BracketLabel>
          {reserveError && <Text style={styles.secondary} accessibilityRole="alert">{reserveError}</Text>}
          {(reserveExpanded ? reserve.data : reserve.data.slice(0, 1)).map((item, index) => (
            <View key={item.transaction_id} style={[styles.reserveRow, index > 0 && styles.rowBorder]}>
              <Text style={styles.secondary}>
                {formatDate(item.date)} · {item.counterparty} · {formatBYN(item.income)}
              </Text>
              <Text style={styles.secondary}>Резерв по демонстрационной ставке {item.rate_percent}%</Text>
              <Button
                label={`Отложить ${formatBYN(item.amount)}`}
                variant="secondary"
                loading={pendingReserve === item.transaction_id}
                disabled={pendingReserve !== null}
                onPress={() => void prepareReserve(item.transaction_id)}
              />
            </View>
          ))}
          {remainingReserveCount > 0 && (
            <Button
              label={reserveExpanded ? 'Свернуть' : `Ещё ${remainingReserveCount} ${reserveNoun}`}
              icon={reserveExpanded ? 'chevron-up' : 'chevron-down'}
              variant="secondary"
              onPress={() => setReserveExpanded((expanded) => !expanded)}
            />
          )}
        </ChamferCard>
      )}

      <View style={styles.sectionHeading}>
        <Text style={styles.sectionTitle} accessibilityRole="header">Последние операции</Text>
        <Button
          label="Подробнее"
          icon="arrow-forward-outline"
          variant="secondary"
          style={styles.details}
          onPress={() => router.push('/history')}
          accessibilityHint="Открыть всю историю операций, налоги и аналитику"
        />
      </View>

      {recent.error ? (
        <ErrorState message={recent.error} onRetry={recent.reload} />
      ) : !recent.data ? (
        <LoadingState />
      ) : !recent.data.items.length ? (
        <EmptyState title="Операций пока нет" />
      ) : (
        <View style={styles.recent}>
          {recent.data.items.map((tx, index) => (
            <View key={tx.id} style={[styles.row, index > 0 && styles.rowBorder]}>
              <TransactionSummary tx={tx} />
            </View>
          ))}
        </View>
      )}
    </Screen>
  );
}

const styles = StyleSheet.create({
  balance: { ...typography.number, color: colors.text, marginVertical: 8 },
  secondary: { ...typography.small, color: colors.textMuted },
  sectionHeading: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', flexWrap: 'wrap', gap: 8 },
  sectionTitle: { ...typography.title, fontSize: 18, color: colors.text },
  details: { minHeight: 44, paddingHorizontal: 12 },
  recent: { borderWidth: 1, borderColor: colors.border, borderRadius: radii.md, backgroundColor: colors.surface },
  row: { padding: 14 },
  reserveRow: { paddingVertical: 10, gap: 6 },
  rowBorder: { borderTopWidth: 1, borderTopColor: colors.border },
});
