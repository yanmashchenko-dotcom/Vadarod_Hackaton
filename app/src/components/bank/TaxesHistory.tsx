import { router } from 'expo-router';
import { useMemo, useState, type ReactNode } from 'react';
import { Pressable, StyleSheet, Text, View } from 'react-native';

import { api } from '../../api/client';
import type { TaxSummary } from '../../api/types';
import { Button } from '../Button';
import { ChamferCard } from '../ChamferCard';
import { Divider } from '../Divider';
import { BracketLabel, SectionLabel, Tag } from '../Labels';
import { OutlineTitle } from '../OutlineTitle';
import { Screen } from '../Screen';
import { SegmentBar } from '../SegmentBar';
import { ErrorState, LoadingState } from '../StateViews';
import { formatBYN, formatDate, periodLabel } from '../../lib/format';
import { useApi } from '../../lib/useApi';
import { useChat } from '../../store/chat';
import { colors, fonts, radii, typography } from '../../theme';

const STATUS: Record<TaxSummary['status'], { label: string; tone: 'accent' | 'danger' | 'success' | 'muted' }> = {
  due: { label: 'К уплате', tone: 'accent' },
  overdue: { label: 'Просрочен', tone: 'danger' },
  paid: { label: 'Уплачен', tone: 'success' },
  in_progress: { label: 'Период идёт', tone: 'muted' },
  nothing_due: { label: 'Нет налога', tone: 'muted' },
};

function recentPeriods(today = new Date()): string[] {
  const res: string[] = [];
  for (let i = 0; i < 4; i++) {
    const d = new Date(today.getFullYear(), today.getMonth() - i, 1);
    res.push(`${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}`);
  }
  const q = Math.floor(today.getMonth() / 3) + 1;
  const prevQ = q === 1 ? `${today.getFullYear() - 1}-Q4` : `${today.getFullYear()}-Q${q - 1}`;
  return [...res, prevQ];
}

export function TaxesHistory({ navigation }: { navigation: ReactNode }) {
  const due = useApi(() => api.taxDue(), []);
  const periods = useMemo(() => recentPeriods(), []);
  const [period, setPeriod] = useState<string | null>(null);
  const activePeriod = period ?? due.data?.period_key ?? null;
  const summary = useApi(() => (activePeriod ? api.taxSummary(activePeriod) : Promise.resolve(null)), [activePeriod]);
  const ledger = useApi(() => (activePeriod ? api.ledger(activePeriod) : Promise.resolve(null)), [activePeriod]);
  const send = useChat((s) => s.send);
  const busy = useChat((s) => s.busy);

  const payViaAgent = () => {
    router.navigate('/chat');
    void send('Оплати налог');
  };

  return (
    <Screen onRefresh={() => { void due.reload(); void summary.reload(); void ledger.reload(); }}
      refreshing={due.loading && !!due.data}>
      {navigation}
      <OutlineTitle solid="Налог" outline="УСН" />

      {due.error ? (
        <ErrorState message={due.error} onRetry={due.reload} />
      ) : !due.data ? (
        <LoadingState />
      ) : (
        <ChamferCard>
          <View style={styles.head}>
            <BracketLabel>{`Ближайший платёж · ${due.data.period_label}`}</BracketLabel>
            <Tag label={STATUS[due.data.status].label} tone={STATUS[due.data.status].tone} />
          </View>
          <Text style={styles.big}>{formatBYN(due.data.due)}</Text>
          <Text style={[typography.body, { color: colors.textMuted }]}>
            {`Срок уплаты — до ${formatDate(due.data.payment_deadline)}, декларация — до ${formatDate(due.data.declaration_deadline)}`}
          </Text>
          <DeadlineBar deadline={due.data.payment_deadline} />
          {due.data.due > 0 && (
            <Button label="Оплатить через агента" icon="sparkles" onPress={payViaAgent} disabled={busy} style={{ alignSelf: 'flex-start', marginTop: 14 }} />
          )}
        </ChamferCard>
      )}

      <Divider />
      <SectionLabel>Расчёт за период</SectionLabel>
      <View style={styles.periods}>
        {periods.map((p) => (
          <Pressable key={p} onPress={() => setPeriod(p)} style={[styles.period, activePeriod === p && styles.periodActive]} accessibilityRole="button" accessibilityState={{ selected: activePeriod === p }}>
            <Text style={[styles.periodText, activePeriod === p && { color: colors.text }]}>{periodLabel(p)}</Text>
          </Pressable>
        ))}
      </View>

      {summary.error ? (
        <ErrorState message={summary.error} onRetry={summary.reload} />
      ) : summary.data ? (
        <View style={styles.card}>
          {summary.data.steps.map((s, i) => (
            <View key={s.label} style={[styles.step, i === summary.data!.steps.length - 1 && styles.stepLast]}>
              <Text style={styles.stepIdx}>{String(i + 1).padStart(2, '0')}</Text>
              <View style={{ flex: 1 }}>
                <Text style={styles.stepLabel}>{s.label}</Text>
                <Text style={styles.stepDetail}>{s.detail}</Text>
              </View>
              <Text style={[styles.stepValue, i === summary.data!.steps.length - 1 && { color: colors.petalRouge }]}>{s.value}</Text>
            </View>
          ))}
          <Text style={styles.formula} selectable>{summary.data.formula}</Text>
          {summary.data.revenue > 0 && (
            <SegmentBar value={summary.data.tax / summary.data.revenue / 0.1} label="Налоговая нагрузка от выручки" valueLabel={`${((summary.data.tax / summary.data.revenue) * 100).toFixed(1)}%`} />
          )}
          {summary.data.warnings.map((w) => (
            <Text key={w} style={styles.warning}>{`• ${w}`}</Text>
          ))}
        </View>
      ) : (
        <LoadingState />
      )}

      {ledger.data && (
        <>
          <SectionLabel>Книга доходов и расходов</SectionLabel>
          <View style={styles.grid}>
            <Stat label="Доходы" value={ledger.data.income_total} />
            <Stat label="Расходы" value={ledger.data.expense_total} />
            <Stat label="Доход в базе" value={ledger.data.base_income} accent />
            <Stat label="Вне базы" value={ledger.data.excluded_income} />
          </View>
          {ledger.data.review_count > 0 && (
            <Text style={styles.warning}>{`${ledger.data.review_count} операц. ждут проверки категории во вкладке «Операции».`}</Text>
          )}
        </>
      )}
      <Text style={styles.disclaimer}>{summary.data?.disclaimer ?? 'Расчёт — подсказка, не юридическая консультация.'}</Text>
    </Screen>
  );
}

function DeadlineBar({ deadline }: { deadline: string }) {
  const end = new Date(`${deadline}T00:00:00`);
  const start = new Date(end.getFullYear(), end.getMonth(), 1);
  const now = new Date();
  const total = end.getTime() - start.getTime();
  const left = Math.ceil((end.getTime() - now.getTime()) / 86400000);
  const progress = total > 0 ? (now.getTime() - start.getTime()) / total : 1;
  return (
    <View style={{ marginTop: 12 }}>
      <SegmentBar value={progress} tone={left <= 3 ? 'danger' : 'accent'} label="До срока уплаты" valueLabel={left >= 0 ? `${left} дн.` : 'срок прошёл'} />
    </View>
  );
}

function Stat({ label, value, accent }: { label: string; value: number; accent?: boolean }) {
  return (
    <View style={styles.stat}>
      <Text style={[typography.label, { color: accent ? colors.petalRouge : colors.textMuted, fontSize: 10 }]}>{label}</Text>
      <Text style={styles.statValue}>{formatBYN(value)}</Text>
    </View>
  );
}

const styles = StyleSheet.create({
  head: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 8 },
  big: { fontFamily: fonts.extrabold, fontSize: 40, lineHeight: 46, color: colors.text, marginVertical: 8, letterSpacing: -1 },
  periods: { flexDirection: 'row', flexWrap: 'wrap', gap: 6 },
  period: { paddingHorizontal: 12, paddingVertical: 7, borderRadius: radii.pill, borderWidth: 1, borderColor: colors.border },
  periodActive: { backgroundColor: colors.primaryButton, borderColor: colors.primaryButton },
  periodText: { fontFamily: fonts.semibold, fontSize: 12, color: colors.textMuted },
  card: { padding: 16, gap: 4, borderRadius: radii.md, borderWidth: 1, borderColor: colors.border, backgroundColor: 'rgba(30, 21, 32, 0.78)' },
  step: { flexDirection: 'row', gap: 12, alignItems: 'center', paddingVertical: 10, borderBottomWidth: 1, borderBottomColor: colors.border },
  stepLast: { borderBottomWidth: 0 },
  stepIdx: { ...typography.label, color: colors.petalRouge, fontSize: 10 },
  stepLabel: { fontFamily: fonts.bold, fontSize: 14, color: colors.text },
  stepDetail: { ...typography.small, fontSize: 12, color: colors.textMuted },
  stepValue: { fontFamily: fonts.extrabold, fontSize: 15, color: colors.text },
  formula: { fontFamily: fonts.semibold, fontSize: 12, color: colors.petalRouge, marginVertical: 10 },
  warning: { ...typography.small, color: colors.warning, marginTop: 4 },
  grid: { flexDirection: 'row', flexWrap: 'wrap', gap: 10 },
  stat: { flexGrow: 1, flexBasis: '45%', padding: 14, gap: 6, borderRadius: radii.md, borderWidth: 1, borderColor: colors.border, backgroundColor: 'rgba(30, 21, 32, 0.78)' },
  statValue: { fontFamily: fonts.extrabold, fontSize: 18, color: colors.text },
  disclaimer: { ...typography.small, color: colors.textFaint, textAlign: 'center', marginTop: 8 },
});
