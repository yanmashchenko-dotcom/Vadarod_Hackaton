import { Ionicons } from '@expo/vector-icons';
import { useState } from 'react';
import { Pressable, StyleSheet, Text, View } from 'react-native';

import { api } from '../../api/client';
import type { AuditEvent } from '../../api/types';
import { Divider } from '../../components/Divider';
import { SectionLabel, Tag } from '../../components/Labels';
import { OutlineTitle } from '../../components/OutlineTitle';
import { Screen } from '../../components/Screen';
import { EmptyState, ErrorState, LoadingState } from '../../components/StateViews';
import { formatDateTime } from '../../lib/format';
import { useApi } from '../../lib/useApi';
import { colors, fonts, radii, typography } from '../../theme';

type Actor = AuditEvent['actor'] | 'all';

const ACTORS: { id: Actor; label: string }[] = [
  { id: 'all', label: 'Все' },
  { id: 'user', label: 'Пользователь' },
  { id: 'agent', label: 'Агент' },
  { id: 'system', label: 'Система' },
];

const ACTION: Record<string, { label: string; icon: keyof typeof Ionicons.glyphMap; tone?: 'danger' | 'success' }> = {
  'agent.request': { label: 'Запрос в чате', icon: 'chatbubble-outline' },
  'agent.tool_call': { label: 'Вызов инструмента', icon: 'construct-outline' },
  'payment.created': { label: 'Платёж создан', icon: 'create-outline' },
  'payment.confirmed': { label: 'Платёж подтверждён', icon: 'checkmark-circle-outline', tone: 'success' },
  'payment.cancelled': { label: 'Платёж отменён', icon: 'close-circle-outline' },
  'payment.rejected': { label: 'Платёж отклонён', icon: 'alert-circle-outline', tone: 'danger' },
  'payment.failed': { label: 'Платёж не исполнен', icon: 'alert-circle-outline', tone: 'danger' },
  'payment.confirm_denied': { label: 'Неверный токен', icon: 'lock-closed-outline', tone: 'danger' },
  'transaction.category_changed': { label: 'Категория изменена', icon: 'pricetag-outline' },
  'transaction.category_suggested': { label: 'AI предложил категорию', icon: 'sparkles-outline' },
  'seed.loaded': { label: 'Демо-данные', icon: 'server-outline' },
};

const ACTOR_LABEL: Record<AuditEvent['actor'], { label: string; tone: 'accent' | 'default' | 'muted' }> = {
  user: { label: 'Пользователь', tone: 'accent' },
  agent: { label: 'Агент', tone: 'default' },
  system: { label: 'Система', tone: 'muted' },
};

export default function JournalScreen() {
  const [actor, setActor] = useState<Actor>('all');
  const audit = useApi(() => api.audit(300), []);
  const items = (audit.data ?? []).filter((e) => actor === 'all' || e.actor === actor);

  return (
    <Screen onRefresh={audit.reload} refreshing={audit.loading && !!audit.data}>
      <SectionLabel>Прозрачность</SectionLabel>
      <OutlineTitle solid="Журнал" outline="аудита" />
      <Text style={[typography.body, { color: colors.textMuted }]}>
        Все действия: запросы, вызовы банковского API агентом, создание, подтверждение и отмена платежей, смена категорий.
      </Text>
      <View style={styles.filters}>
        {ACTORS.map((a) => (
          <Pressable key={a.id} onPress={() => setActor(a.id)} style={[styles.filter, actor === a.id && styles.filterActive]} accessibilityRole="tab" accessibilityState={{ selected: actor === a.id }}>
            <Text style={[styles.filterText, actor === a.id && { color: colors.text }]}>{a.label}</Text>
          </Pressable>
        ))}
      </View>
      <Divider />
      {audit.error ? (
        <ErrorState message={audit.error} onRetry={audit.reload} />
      ) : !audit.data ? (
        <LoadingState />
      ) : items.length === 0 ? (
        <EmptyState title="Записей нет" hint="Спросите что-нибудь агента — его действия появятся здесь." />
      ) : (
        <View style={{ gap: 8 }}>
          {items.map((e) => <AuditRow key={e.id} e={e} />)}
        </View>
      )}
    </Screen>
  );
}

function AuditRow({ e }: { e: AuditEvent }) {
  const [open, setOpen] = useState(false);
  const meta = ACTION[e.action] ?? { label: e.action, icon: 'ellipse-outline' as const };
  const color = meta.tone === 'danger' ? colors.danger : meta.tone === 'success' ? colors.success : colors.petalRouge;
  const hasDetails = Object.keys(e.details ?? {}).length > 0;
  return (
    <Pressable style={styles.row} onPress={() => hasDetails && setOpen((o) => !o)} accessibilityRole="button" accessibilityState={{ expanded: open }} accessibilityLabel={`${meta.label}: ${e.summary}`}>
      <View style={styles.rowHead}>
        <Ionicons name={meta.icon} size={16} color={color} />
        <Text style={[styles.action, { color }]}>{meta.label}</Text>
        <Tag label={ACTOR_LABEL[e.actor].label} tone={ACTOR_LABEL[e.actor].tone} />
        <Text style={styles.time}>{formatDateTime(e.ts)}</Text>
      </View>
      <Text style={styles.summary}>{e.summary}</Text>
      {open && <Text style={styles.code} selectable>{JSON.stringify(e.details, null, 2)}</Text>}
    </Pressable>
  );
}

const styles = StyleSheet.create({
  filters: { flexDirection: 'row', flexWrap: 'wrap', gap: 6 },
  filter: { paddingHorizontal: 14, paddingVertical: 8, borderRadius: radii.pill, borderWidth: 1, borderColor: colors.border },
  filterActive: { backgroundColor: colors.primaryButton, borderColor: colors.primaryButton },
  filterText: { fontFamily: fonts.semibold, fontSize: 13, color: colors.textMuted },
  row: { padding: 12, gap: 6, borderRadius: radii.md, borderWidth: 1, borderColor: colors.border, backgroundColor: 'rgba(30, 21, 32, 0.78)', borderLeftWidth: 2, borderLeftColor: colors.vintageBerry },
  rowHead: { flexDirection: 'row', alignItems: 'center', gap: 8, flexWrap: 'wrap' },
  action: { fontFamily: fonts.bold, fontSize: 13 },
  time: { fontFamily: fonts.medium, fontSize: 11, color: colors.textFaint, marginLeft: 'auto' },
  summary: { ...typography.small, color: colors.text },
  code: { fontFamily: fonts.medium, fontSize: 11, color: colors.textMuted, padding: 8, borderRadius: radii.sm, backgroundColor: colors.bgDeep },
});
