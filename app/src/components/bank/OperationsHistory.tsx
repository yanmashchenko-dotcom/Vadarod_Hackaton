import { useState, type ReactNode } from 'react';
import { Pressable, ScrollView, StyleSheet, Text, View } from 'react-native';

import { api } from '../../api/client';
import type { Transaction } from '../../api/types';
import { CategorySheet } from '../CategorySheet';
import { Divider } from '../Divider';
import { Tag } from '../Labels';
import { Screen } from '../Screen';
import { SegmentBar } from '../SegmentBar';
import { EmptyState, ErrorState, LoadingState } from '../StateViews';
import { exchangeRateLabel } from '../../lib/displayCurrency';
import { useDisplayCurrency } from '../../store/profile';
import { formatBYN } from '../../lib/format';
import { useApi } from '../../lib/useApi';
import { useChat } from '../../store/chat';
import { colors, fonts, radii, typography } from '../../theme';
import { TransactionSummary } from './TransactionSummary';

type Filter = 'all' | 'in' | 'out' | 'review';
const FILTERS: { id: Filter; label: string }[] = [
  { id: 'all', label: 'Все' },
  { id: 'in', label: 'Поступления' },
  { id: 'out', label: 'Списания' },
  { id: 'review', label: 'На проверке' },
];

const SOURCE: Record<Transaction['category_source'], string> = {
  rule: 'правило', user_rule: 'ваше правило', user: 'вручную', llm: 'AI', none: 'нет',
};

export function OperationsHistory({ navigation }: { navigation: ReactNode }) {
  const rateLabel = exchangeRateLabel(useDisplayCurrency());
  const [filter, setFilter] = useState<Filter>('all');
  const [editing, setEditing] = useState<Transaction | null>(null);
  const [toast, setToast] = useState<string | null>(null);
  const categories = useApi(() => api.categories(), []);
  const txs = useApi(
    () => api.transactionHistory({
      direction: filter === 'in' || filter === 'out' ? filter : undefined,
      needs_review: filter === 'review' ? true : undefined,
    }),
    [filter],
  );
  const bumpData = useChat((state) => state.bumpData);

  return (
    <Screen refreshing={txs.loading && !!txs.data} onRefresh={txs.reload}>
      {navigation}
      {rateLabel && <Text style={[typography.small, { color: colors.textMuted }]}>{rateLabel}</Text>}
      <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={styles.filters} accessibilityRole="tablist">
        {FILTERS.map((f) => (
          <Pressable
            key={f.id}
            onPress={() => setFilter(f.id)}
            style={[styles.filter, filter === f.id && styles.filterActive]}
            accessibilityRole="tab"
            accessibilityState={{ selected: filter === f.id }}
          >
            <Text style={[styles.filterText, filter === f.id && { color: colors.text }]}>{f.label}</Text>
          </Pressable>
        ))}
      </ScrollView>
      {toast && <Text style={[typography.small, { color: colors.success }]} accessibilityLiveRegion="polite">{toast}</Text>}
      <Divider />

      {txs.error ? (
        <ErrorState message={txs.error} onRetry={txs.reload} />
      ) : !txs.data ? (
        <LoadingState />
      ) : txs.data.length === 0 ? (
        <EmptyState title={filter === 'review' ? 'Все операции классифицированы' : 'Операций нет'} hint="Попросите агента показать операции за другой период." />
      ) : (
        <View style={{ gap: 10 }}>
          {txs.data.map((t) => (
            <TxRow key={t.id} tx={t} onPress={() => setEditing(t)} />
          ))}
        </View>
      )}

      <CategorySheet
        tx={editing}
        categories={categories.data ?? []}
        onClose={() => setEditing(null)}
        onSaved={(m) => { setToast(m); bumpData(); }}
      />
    </Screen>
  );
}

function TxRow({ tx, onPress }: { tx: Transaction; onPress: () => void }) {
  const incoming = tx.direction === 'in';
  const effectTag = tx.needs_review
    ? <Tag label="Требует проверки" tone="danger" />
    : tx.tax_effect > 0
      ? <Tag label="В базе" tone="accent" />
      : tx.tax_effect < 0
        ? <Tag label="Уменьшает базу" tone="accent" />
        : <Tag label="Не в базе" tone="muted" />;
  return (
    <Pressable
      onPress={onPress}
      style={(st) => {
        const { hovered, focused } = st as typeof st & { hovered?: boolean; focused?: boolean };
        return [styles.row, tx.needs_review && styles.rowReview, hovered && { borderColor: colors.borderStrong }, focused && styles.focus];
      }}
      accessibilityRole="button"
      accessibilityLabel={`${tx.counterparty_name}, ${formatBYN(incoming ? tx.amount : -tx.amount, { sign: true })}, ${tx.category_title}`}
      accessibilityHint="Изменить категорию"
    >
      <TransactionSummary tx={tx} />
      <View style={styles.rowBottom}>
        <Tag label={tx.category_title} />
        {effectTag}
        <Text style={styles.source}>{`источник: ${SOURCE[tx.category_source]}`}</Text>
      </View>
      <Text style={styles.reason}>{tx.category_reason}</Text>
      {tx.category_source === 'llm' && (
        <SegmentBar value={tx.category_confidence} segments={20} label="Уверенность AI" valueLabel={`${Math.round(tx.category_confidence * 100)}%`} />
      )}
    </Pressable>
  );
}

const styles = StyleSheet.create({
  filters: { flexDirection: 'row', gap: 4, padding: 4, borderRadius: radii.pill, borderWidth: 1, borderColor: colors.border, alignSelf: 'flex-start', backgroundColor: 'rgba(32,19,31,0.55)' },
  filter: { paddingHorizontal: 14, paddingVertical: 8, borderRadius: radii.pill },
  filterActive: { backgroundColor: colors.primaryButton },
  filterText: { fontFamily: fonts.semibold, fontSize: 13, color: colors.textMuted },
  row: { padding: 14, gap: 8, borderRadius: radii.md, borderWidth: 1, borderColor: colors.border, backgroundColor: 'rgba(30, 21, 32, 0.78)' },
  rowReview: { borderColor: 'rgba(255,62,65,0.55)' },
  rowBottom: { flexDirection: 'row', flexWrap: 'wrap', alignItems: 'center', gap: 6 },
  source: { fontFamily: fonts.medium, fontSize: 11, color: colors.textFaint },
  reason: { fontFamily: fonts.medium, fontSize: 12, lineHeight: 17, color: colors.textMuted },
  focus: { outlineColor: colors.petalRouge, outlineWidth: 2, outlineStyle: 'solid' } as object,
});
