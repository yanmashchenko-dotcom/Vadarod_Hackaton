import { Ionicons } from '@expo/vector-icons';
import { useIsFocused } from 'expo-router';
import { StyleSheet, Text, View } from 'react-native';

import { api } from '../../api/client';
import type { DecisionReceipt } from '../../api/types';
import { DecisionReceiptCard } from '../../components/DecisionReceiptCard';
import { OutlineTitle } from '../../components/OutlineTitle';
import { Screen } from '../../components/Screen';
import { EmptyState, ErrorState, LoadingState } from '../../components/StateViews';
import { formatDateTime } from '../../lib/format';
import { useApi } from '../../lib/useApi';
import { colors, fonts, radii, typography } from '../../theme';

export default function JournalScreen() {
  const focused = useIsFocused();
  const audit = useApi(() => focused ? api.audit(300) : Promise.resolve(null), [focused]);

  return (
    <Screen onRefresh={audit.reload} refreshing={audit.loading && !!audit.data}>
      <OutlineTitle solid="Журнал" outline="решений" />
      {audit.error ? (
        <ErrorState message={audit.error} onRetry={audit.reload} />
      ) : !audit.data ? (
        <LoadingState />
      ) : audit.data.length === 0 ? (
        <EmptyState title="Запросов пока нет" hint="Напишите агенту в чате, и запрос появится здесь." />
      ) : (
        <View style={styles.list}>
          {audit.data.map((event) => event.details.receipt ? (
            <DecisionReceiptCard key={event.id} receipt={event.details.receipt as DecisionReceipt} />
          ) : (
            <View key={event.id} style={styles.row}>
              <View style={styles.head}>
                <Ionicons name="chatbubble-outline" size={16} color={colors.petalRouge} />
                <Text style={styles.label}>{event.action === 'agent.request' ? 'Запрос в чате' : event.action === 'agent.tool_call' ? 'Шаг агента' : 'Событие банка'}</Text>
                <Text style={styles.time}>{formatDateTime(event.ts)}</Text>
              </View>
              <Text style={styles.summary} selectable>{event.summary}</Text>
            </View>
          ))}
        </View>
      )}
    </Screen>
  );
}

const styles = StyleSheet.create({
  list: { gap: 8 },
  row: { padding: 14, gap: 6, borderRadius: radii.md, borderWidth: 1, borderColor: colors.border, backgroundColor: colors.surface, borderLeftWidth: 2, borderLeftColor: colors.vintageBerry },
  head: { flexDirection: 'row', alignItems: 'center', gap: 8, flexWrap: 'wrap' },
  label: { fontFamily: fonts.bold, fontSize: 13, color: colors.petalRouge },
  time: { fontFamily: fonts.medium, fontSize: 11, color: colors.textMuted, marginLeft: 'auto' },
  summary: { ...typography.body, color: colors.text },
});
