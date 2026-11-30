import { Ionicons } from '@expo/vector-icons';
import { useState } from 'react';
import { Pressable, ScrollView, StyleSheet, Text, View } from 'react-native';

import { api } from '../../api/client';
import type { Transaction } from '../../api/types';
import { CategorySheet } from '../../components/CategorySheet';
import { ChamferCard } from '../../components/ChamferCard';
import { Divider } from '../../components/Divider';
import { BracketLabel, SectionLabel, Tag } from '../../components/Labels';
import { OutlineTitle } from '../../components/OutlineTitle';
import { Screen } from '../../components/Screen';
import { SegmentBar } from '../../components/SegmentBar';
import { EmptyState, ErrorState, LoadingState } from '../../components/StateViews';
import { formatBYN, formatDate } from '../../lib/format';
import { useApi } from '../../lib/useApi';
import { colors, fonts, radii, typography } from '../../theme';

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

export default function OperationsScreen() {
  const [filter, setFilter] = useState<Filter>('all');
  const [editing, setEditing] = useState<Transaction | null>(null);
  const [toast, setToast] = useState<string | null>(null);
  const balance = useApi(() => api.balance(), []);
  const categories = useApi(() => api.categories(), []);
  const txs = useApi(
    () => api.transactions({
      limit: 200,
      direction: filter === 'in' || filter === 'out' ? filter : undefined,
      needs_review: filter === 'review' ? true : undefined,
    }),
    [filter],
  );

  const refresh = () => {
    void balance.reload();
    void txs.reload();
  };

  return (
    <Screen refreshing={txs.loading && !!txs.data} onRefresh={refresh}>
      <SectionLabel>Бизнес-счёт</SectionLabel>
      <OutlineTitle solid="Операции" outline="счёта" />

      {balance.error ? (
        <ErrorState message={balance.error} onRetry={balance.reload} />
      ) : balance.data ? (
        <ChamferCard>
          <BracketLabel>{balance.data.primary.title}</BracketLabel>
          <Text style={styles.big} accessibilityLabel={`Баланс ${formatBYN(balance.data.primary.balance)}`}>{formatBYN(balance.data.primary.balance)}</Text>
          <Text style={[typography.small, { color: colors.textMuted }]}>{balance.data.primary.number}</Text>
          {balance.data.accounts.filter((a) => !a.is_primary).map((a) => (
            <Text key={a.id} style={[typography.small, { color: colors.textMuted, marginTop: 6 }]}>{`${a.title}: ${formatBYN(a.balance)}`}</Text>
          ))}
        </ChamferCard>
      ) : (
        <LoadingState />
      )}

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
      ) : txs.data.items.length === 0 ? (
        <EmptyState title={filter === 'review' ? 'Все операции классифицированы' : 'Операций нет'} hint="Попросите агента показать операции за другой период." />
      ) : (
        <View style={{ gap: 10 }}>
          {txs.data.items.map((t) => (
            <TxRow key={t.id} tx={t} onPress={() => setEditing(t)} />
          ))}
        </View>
      )}

      <CategorySheet
        tx={editing}
        categories={categories.data ?? []}
        onClose={() => setEditing(null)}
        onSaved={(m) => { setToast(m); refresh(); }}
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
      <View style={styles.rowTop}>
        <View style={[styles.dirIcon, { backgroundColor: incoming ? 'rgba(91,214,155,0.12)' : 'rgba(255,112,153,0.12)' }]}>
          <Ionicons name={incoming ? 'arrow-down' : 'arrow-up'} size={16} color={incoming ? colors.success : colors.petalRouge} />
        </View>
        <View style={{ flex: 1 }}>
          <Text style={styles.cp} numberOfLines={1}>{tx.counterparty_name}</Text>
          <Text style={styles.purpose} numberOfLines={2}>{tx.purpose}</Text>
        </View>
        <View style={{ alignItems: 'flex-end' }}>
          <Text style={[styles.amount, { color: incoming ? colors.success : colors.text }]}>
            {formatBYN(incoming ? tx.amount : -tx.amount, { sign: true })}
          </Text>
          <Text style={styles.date}>{formatDate(tx.booked_at)}</Text>
        </View>
      </View>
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
  big: { fontFamily: fonts.extrabold, fontSize: 36, lineHeight: 42, color: colors.text, marginVertical: 8, letterSpacing: -0.8 },
  filters: { flexDirection: 'row', gap: 4, padding: 4, borderRadius: radii.pill, borderWidth: 1, borderColor: colors.border, alignSelf: 'flex-start', backgroundColor: 'rgba(32,19,31,0.55)' },
  filter: { paddingHorizontal: 14, paddingVertical: 8, borderRadius: radii.pill },
  filterActive: { backgroundColor: colors.primaryButton },
  filterText: { fontFamily: fonts.semibold, fontSize: 13, color: colors.textMuted },
  row: { padding: 14, gap: 8, borderRadius: radii.md, borderWidth: 1, borderColor: colors.border, backgroundColor: 'rgba(30, 21, 32, 0.78)' },
  rowReview: { borderColor: 'rgba(255,62,65,0.55)' },
  rowTop: { flexDirection: 'row', gap: 12, alignItems: 'flex-start' },
  dirIcon: { width: 32, height: 32, borderRadius: 16, alignItems: 'center', justifyContent: 'center' },
  cp: { fontFamily: fonts.bold, fontSize: 15, color: colors.text },
  purpose: { ...typography.small, color: colors.textMuted },
  amount: { fontFamily: fonts.extrabold, fontSize: 15 },
  date: { ...typography.small, fontSize: 12, color: colors.textFaint },
  rowBottom: { flexDirection: 'row', flexWrap: 'wrap', alignItems: 'center', gap: 6 },
  source: { fontFamily: fonts.medium, fontSize: 11, color: colors.textFaint },
  reason: { fontFamily: fonts.medium, fontSize: 12, lineHeight: 17, color: colors.textMuted },
  focus: { outlineColor: colors.petalRouge, outlineWidth: 2, outlineStyle: 'solid' } as object,
});
