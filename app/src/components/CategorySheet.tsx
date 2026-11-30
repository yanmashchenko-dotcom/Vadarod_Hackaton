import { Ionicons } from '@expo/vector-icons';
import { useState } from 'react';
import { Modal, Pressable, ScrollView, StyleSheet, Switch, Text, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { api, ApiError } from '../api/client';
import type { Category, Transaction } from '../api/types';
import { formatBYN, formatDate } from '../lib/format';
import { useLayout } from '../lib/useLayout';
import { colors, fonts, radii, spacing, typography } from '../theme';
import { Button } from './Button';
import { SectionLabel } from './Labels';

interface Props {
  tx: Transaction | null;
  categories: Category[];
  onClose: () => void;
  onSaved: (message: string) => void;
}

/** Ручная смена категории операции с опцией «запомнить как правило». */
export function CategorySheet({ tx, categories, onClose, onSaved }: Props) {
  const insets = useSafeAreaInsets();
  const { wide } = useLayout();
  const [choice, setChoice] = useState<string | null>(null);
  const [remember, setRemember] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  if (!tx) return null;

  const options = categories.filter((c) => c.direction === 'any' || c.direction === tx.direction);
  const selected = choice ?? tx.category;

  const save = async () => {
    if (!selected) return;
    setSaving(true);
    setError(null);
    try {
      const canByCounterparty = tx.counterparty_id !== null;
      const r = await api.setCategory(tx.id, {
        category: selected,
        remember,
        remember_by: canByCounterparty ? 'counterparty' : 'keyword',
        keyword: canByCounterparty ? undefined : tx.purpose.slice(0, 40),
      });
      const extra = r.reclassified_ids.length ? ` Ещё ${r.reclassified_ids.length} операц. переклассифицировано по правилу.` : '';
      onSaved(`Категория обновлена${r.rule_created ? ' и запомнена как правило' : ''}.${extra}`);
      setChoice(null);
      onClose();
    } catch (e) {
      setError(e instanceof ApiError ? e.message : 'Не удалось сохранить');
    } finally {
      setSaving(false);
    }
  };

  return (
    <Modal transparent visible animationType={wide ? 'fade' : 'slide'} onRequestClose={onClose}>
      <View style={[styles.backdrop, wide && { justifyContent: 'center', alignItems: 'center' }]}>
        <Pressable style={StyleSheet.absoluteFill} onPress={onClose} accessibilityLabel="Закрыть" />
        <View style={[styles.sheet, wide ? styles.dialog : { paddingBottom: insets.bottom + 16 }]} accessibilityViewIsModal>
          <SectionLabel>Категория операции</SectionLabel>
          <Text style={styles.title}>{tx.counterparty_name}</Text>
          <Text style={[typography.small, { color: colors.textMuted }]}>
            {`${formatDate(tx.booked_at)} · ${formatBYN(tx.direction === 'in' ? tx.amount : -tx.amount, { sign: true })} · ${tx.purpose}`}
          </Text>
          <ScrollView style={{ maxHeight: 340 }} contentContainerStyle={{ gap: 6, paddingVertical: 10 }}>
            {options.map((c) => {
              const active = selected === c.id;
              return (
                <Pressable
                  key={c.id}
                  onPress={() => setChoice(c.id)}
                  style={[styles.option, active && styles.optionActive]}
                  accessibilityRole="radio"
                  accessibilityState={{ checked: active }}
                  accessibilityLabel={`${c.title}. ${c.base_note}`}
                >
                  <Ionicons name={active ? 'radio-button-on' : 'radio-button-off'} size={18} color={active ? colors.petalRouge : colors.textFaint} />
                  <View style={{ flex: 1 }}>
                    <Text style={styles.optionTitle}>{c.title}</Text>
                    <Text style={styles.optionNote}>{c.base_note}</Text>
                  </View>
                </Pressable>
              );
            })}
          </ScrollView>
          <View style={styles.rememberRow}>
            <Text style={[typography.small, { color: colors.text, flex: 1 }]}>
              {tx.counterparty_id !== null ? 'Запомнить для этого контрагента' : 'Запомнить по назначению платежа'}
            </Text>
            <Switch value={remember} onValueChange={setRemember} trackColor={{ true: colors.rosePunch, false: colors.vintageGrape }} accessibilityLabel="Запомнить как правило" />
          </View>
          {error && <Text style={[typography.small, { color: colors.danger }]} accessibilityRole="alert">{error}</Text>}
          <View style={{ flexDirection: 'row', gap: 10, marginTop: 8 }}>
            <Button label="Отмена" variant="secondary" onPress={onClose} style={{ flex: 1 }} />
            <Button label="Сохранить" onPress={save} loading={saving} disabled={!selected} style={{ flex: 1 }} />
          </View>
        </View>
      </View>
    </Modal>
  );
}

const styles = StyleSheet.create({
  backdrop: { flex: 1, justifyContent: 'flex-end', backgroundColor: 'rgba(8,5,10,0.72)' },
  sheet: { backgroundColor: colors.bg, borderTopLeftRadius: radii.lg, borderTopRightRadius: radii.lg, padding: spacing.lg, gap: 6, borderTopWidth: 1, borderColor: colors.borderStrong },
  dialog: { width: '100%', maxWidth: 520, borderRadius: radii.lg, borderWidth: 1 },
  title: { fontFamily: fonts.extrabold, fontSize: 20, color: colors.text, marginTop: 6 },
  option: { flexDirection: 'row', gap: 10, alignItems: 'flex-start', padding: 12, borderRadius: radii.md, borderWidth: 1, borderColor: colors.border },
  optionActive: { borderColor: colors.petalRouge, backgroundColor: 'rgba(223,54,124,0.10)' },
  optionTitle: { fontFamily: fonts.bold, fontSize: 14, color: colors.text },
  optionNote: { ...typography.small, fontSize: 12, color: colors.textMuted },
  rememberRow: { flexDirection: 'row', alignItems: 'center', gap: 10, paddingVertical: 6 },
});
