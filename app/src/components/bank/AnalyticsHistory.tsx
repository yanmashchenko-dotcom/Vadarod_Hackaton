import { useMemo, useState, type ReactNode } from 'react';
import { Pressable, StyleSheet, Text, View } from 'react-native';

import { api } from '../../api/client';
import type { ForecastOut } from '../../api/types';
import { monthlyCashFlow } from '../../lib/analytics';
import { exchangeRateLabel, formatDisplayAmount, type Currency } from '../../lib/displayCurrency';
import { useDisplayCurrency } from '../../store/profile';
import { formatDate, periodLabel } from '../../lib/format';
import { useApi } from '../../lib/useApi';
import { colors, fonts, radii, typography } from '../../theme';
import { ChamferCard } from '../ChamferCard';
import { Screen } from '../Screen';
import { EmptyState, ErrorState, LoadingState } from '../StateViews';

const BAR_HEIGHT = 124;
const HORIZONS = [30, 60];

export function AnalyticsHistory({ navigation }: { navigation: ReactNode }) {
  const currency = useDisplayCurrency();
  const rateLabel = exchangeRateLabel(currency);
  const [horizon, setHorizon] = useState(30);
  const transactions = useApi(() => api.transactionHistory({}), []);
  const forecast = useApi(() => api.forecast(horizon), [horizon]);
  const months = useMemo(() => monthlyCashFlow(transactions.data ?? []), [transactions.data]);

  return (
    <Screen
      onRefresh={() => { void transactions.reload(); void forecast.reload(); }}
      refreshing={(transactions.loading && !!transactions.data) || (forecast.loading && !!forecast.data)}
    >
      {navigation}
      <Text style={styles.muted}>Аналитика носит информационный характер.</Text>
      {rateLabel && <Text style={styles.muted}>{rateLabel}</Text>}
      {transactions.error ? (
        <ErrorState message={transactions.error} onRetry={transactions.reload} />
      ) : !transactions.data ? (
        <LoadingState label="Загружаем операции…" />
      ) : months.length ? (
        <CashFlow months={months} currency={currency} />
      ) : (
        <EmptyState title="Пока нет данных для графика" hint="Поступления и списания появятся здесь после первой операции." />
      )}

      <View style={styles.section}>
        <Text style={styles.heading} accessibilityRole="header">Прогноз остатка</Text>
        <View style={styles.horizons} accessibilityRole="tablist">
          {HORIZONS.map((days) => (
            <Pressable
              key={days}
              accessibilityRole="tab"
              accessibilityState={{ selected: days === horizon }}
              onPress={() => setHorizon(days)}
              style={[styles.horizon, days === horizon && styles.horizonActive]}
            >
              <Text style={[styles.horizonText, days === horizon && styles.activeText]}>{days} дней</Text>
            </Pressable>
          ))}
        </View>
        {forecast.error ? (
          <ErrorState message={forecast.error} onRetry={forecast.reload} />
        ) : !forecast.data || forecast.data.horizon_days !== horizon ? (
          <LoadingState label="Считаем прогноз…" />
        ) : (
          <ForecastDetails forecast={forecast.data} currency={currency} />
        )}
      </View>
    </Screen>
  );
}

function CashFlow({ months, currency }: { months: ReturnType<typeof monthlyCashFlow>; currency: Currency }) {
  const [selectedKey, setSelectedKey] = useState<string>();
  const selected = months.find((month) => month.key === selectedKey) ?? months[months.length - 1];
  const maxAmount = Math.max(...months.flatMap((month) => [month.income, month.outflow]));
  const unit = 10 ** Math.floor(Math.log10(Math.max(1, maxAmount)));
  const scale = Math.ceil(Math.max(1, maxAmount) / unit) * unit;

  return (
    <ChamferCard hatch={false}>
      <Text style={styles.heading} accessibilityRole="header">Движение денег</Text>
      <Text style={styles.muted}>Последние 6 месяцев выписки · без переводов между своими счетами</Text>
      <View style={styles.legend}>
        <Legend color={colors.success} label="Поступления" />
        <Legend color={colors.petalRouge} label="Списания" />
      </View>
      <View style={styles.chart}>
        <View style={styles.grid} pointerEvents="none">
          {[scale, scale / 2, 0].map((value) => (
            <View style={styles.gridLine} key={value} />
          ))}
        </View>
        {months.map((month) => (
          <Pressable
            key={month.key}
            onPress={() => setSelectedKey(month.key)}
            accessibilityRole="button"
            accessibilityState={{ selected: month.key === selected.key }}
            accessibilityLabel={`${periodLabel(month.key)}. Поступления ${formatDisplayAmount(month.income, currency)}, списания ${formatDisplayAmount(month.outflow, currency)}`}
            style={[styles.column, month.key === selected.key && styles.columnActive]}
          >
            <View style={styles.bars}>
              <View style={[styles.bar, { height: month.income / scale * BAR_HEIGHT, backgroundColor: colors.success }]} />
              <View style={[styles.bar, { height: month.outflow / scale * BAR_HEIGHT, backgroundColor: colors.petalRouge }]} />
            </View>
            <Text style={[styles.month, month.key === selected.key && styles.activeText]}>{periodLabel(month.key).slice(0, 3)}.</Text>
          </Pressable>
        ))}
      </View>

      <View style={styles.periodHeading}>
        <Text style={styles.subheading}>{periodLabel(selected.key)}</Text>
        <Text style={styles.muted}>Операций · {selected.count}</Text>
      </View>
      <View style={styles.metrics}>
        <Amount currency={currency} label="Поступления" amount={selected.income} color={colors.success} />
        <Amount currency={currency} label="Списания" amount={selected.outflow} color={colors.petalRouge} />
        <Amount currency={currency} label="Чистый поток" amount={selected.net} />
      </View>
      {selected.categories.length > 0 && (
        <View style={styles.breakdown}>
          <Text style={styles.subheading} accessibilityRole="header">Куда ушли деньги</Text>
          {selected.categories.map(({ label, amount }) => (
            <View key={label} style={styles.category}>
              <View style={styles.row}>
                <Text style={styles.rowLabel}>{label}</Text>
                <Text style={styles.rowValue}>{formatDisplayAmount(amount, currency)}</Text>
              </View>
              <View style={styles.track}>
                <View style={[styles.fill, { width: `${amount / selected.outflow * 100}%` }]} />
              </View>
            </View>
          ))}
        </View>
      )}
    </ChamferCard>
  );
}

function ForecastDetails({ forecast, currency }: { forecast: ForecastOut; currency: Currency }) {
  const calendar = [
    ...forecast.planned_outflows.map((item) => ({
      ...item, amount: -item.amount,
      note: item.source === 'invoice' ? 'Неоплаченный счёт · без указанного срока' :
        item.kind === 'fact' ? 'По данным банка' : 'Плановое списание',
    })),
    ...(forecast.expected_inflows ?? []).map((item) => ({
      ...item, title: 'Ожидаемая выручка', note: 'Оценка по истории',
    })),
  ].sort((a, b) => a.date.localeCompare(b.date));
  return (
    <>
      <ChamferCard accent={forecast.projected_balance < 0 ? colors.warning : colors.success} hatch={false}>
        <Text style={styles.muted}>Ожидаемый остаток · через {forecast.horizon_days} дней</Text>
        <Text style={styles.balance}>{formatDisplayAmount(forecast.projected_balance, currency)}</Text>
        <View style={styles.breakdown}>
          <Detail label="Текущий остаток" value={formatDisplayAmount(forecast.balance, currency)} />
          <Detail label="Плановые списания, включая налоги" value={formatDisplayAmount(-forecast.planned_total, currency)} />
          <Detail label="Ожидаемая выручка" value={formatDisplayAmount(forecast.expected_inflow, currency, { sign: true })} />
        </View>
        <Text style={styles.note}>Выручка оценена по трём полным месяцам. В календаре она условно приходится на конец месяца.</Text>
        {forecast.gaps.map((gap) => <Text key={gap} style={[styles.note, { color: colors.warning }]}>{gap}</Text>)}
      </ChamferCard>
      {calendar.length > 0 && (
        <View style={styles.paymentList}>
          <Text style={styles.subheading} accessibilityRole="header">Платёжный календарь</Text>
          {calendar.map((item, index) => (
            <View key={`${item.date}-${item.title}-${index}`} style={styles.payment}>
              <Detail label={item.title} value={formatDisplayAmount(item.amount, currency, { sign: true })} />
              <Text style={styles.muted}>{formatDate(item.date)} · {item.note}</Text>
            </View>
          ))}
        </View>
      )}
    </>
  );
}

function Legend({ color, label }: { color: string; label: string }) {
  return <View style={styles.legendItem}><View style={[styles.dot, { backgroundColor: color }]} /><Text style={styles.muted}>{label}</Text></View>;
}

function Amount({ label, amount, currency, color = colors.text }: { label: string; amount: number; currency: Currency; color?: string }) {
  return (
    <View style={styles.metric}>
      <Text style={styles.muted}>{label}</Text>
      <Text style={[styles.metricValue, { color }]}>{formatDisplayAmount(amount, currency)}</Text>
    </View>
  );
}

function Detail({ label, value }: { label: string; value: string }) {
  return <View style={styles.row}><Text style={styles.rowLabel}>{label}</Text><Text style={styles.rowValue}>{value}</Text></View>;
}

const styles = StyleSheet.create({
  section: { gap: 12 },
  heading: { ...typography.title, color: colors.text },
  subheading: { ...typography.bodyStrong, color: colors.text },
  muted: { ...typography.small, color: colors.textMuted },
  legend: { flexDirection: 'row', flexWrap: 'wrap', gap: 14, marginTop: 16 },
  legendItem: { flexDirection: 'row', alignItems: 'center', gap: 6 },
  dot: { width: 8, height: 8, borderRadius: 4 },
  chart: { flexDirection: 'row', position: 'relative', marginTop: 12 },
  grid: { position: 'absolute', top: 6, left: 0, right: 0, height: BAR_HEIGHT, justifyContent: 'space-between' },
  gridLine: { borderTopWidth: StyleSheet.hairlineWidth, borderColor: colors.border },
  column: { flex: 1, minWidth: 0, paddingVertical: 6, borderRadius: radii.sm, alignItems: 'center' },
  columnActive: { backgroundColor: 'rgba(255,112,153,0.12)' },
  bars: { height: BAR_HEIGHT, flexDirection: 'row', alignItems: 'flex-end', gap: 3 },
  bar: { width: 10, borderTopLeftRadius: 3, borderTopRightRadius: 3 },
  month: { ...typography.small, color: colors.textMuted, marginTop: 5, fontSize: 11 },
  activeText: { color: colors.text, fontFamily: fonts.bold },
  periodHeading: { flexDirection: 'row', justifyContent: 'space-between', flexWrap: 'wrap', gap: 4, marginTop: 16 },
  metrics: { flexDirection: 'row', flexWrap: 'wrap', gap: 6, marginTop: 8 },
  metric: { flex: 1, minWidth: 110, backgroundColor: colors.surfaceRaised, borderRadius: radii.sm, padding: 8 },
  metricValue: { ...typography.bodyStrong, fontSize: 14, fontVariant: ['tabular-nums'] },
  breakdown: { gap: 8, marginTop: 14 },
  category: { gap: 4 },
  row: { flexDirection: 'row', justifyContent: 'space-between', gap: 8 },
  rowLabel: { ...typography.small, color: colors.textMuted, flexShrink: 1 },
  rowValue: { ...typography.small, color: colors.text, fontFamily: fonts.bold, fontVariant: ['tabular-nums'] },
  track: { height: 4, borderRadius: 2, backgroundColor: colors.segmentEmpty },
  fill: { height: '100%', borderRadius: 2, backgroundColor: colors.petalRouge },
  horizons: { flexDirection: 'row', gap: 6 },
  horizon: { flex: 1, minHeight: 44, alignItems: 'center', justifyContent: 'center', borderRadius: radii.pill, backgroundColor: colors.surface, borderWidth: 1, borderColor: colors.border },
  horizonActive: { backgroundColor: colors.primaryButton },
  horizonText: { ...typography.small, color: colors.textMuted },
  balance: { ...typography.number, color: colors.text, marginTop: 4 },
  note: { ...typography.small, color: colors.textMuted, marginTop: 10 },
  paymentList: { gap: 10, padding: 16, borderRadius: radii.md, borderWidth: 1, borderColor: colors.border, backgroundColor: colors.surface },
  payment: { gap: 2, borderTopWidth: StyleSheet.hairlineWidth, borderColor: colors.border, paddingTop: 8 },
});
