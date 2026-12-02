import { Ionicons } from '@expo/vector-icons';
import { router } from 'expo-router';
import { useState } from 'react';
import { Pressable, StyleSheet, Text, View } from 'react-native';

import { AnalyticsHistory } from '../../../components/bank/AnalyticsHistory';
import { OperationsHistory } from '../../../components/bank/OperationsHistory';
import { TaxesHistory } from '../../../components/bank/TaxesHistory';
import { OutlineTitle } from '../../../components/OutlineTitle';
import { colors, radii, typography } from '../../../theme';

const sections = [
  { id: 'operations', label: 'Операции', Screen: OperationsHistory },
  { id: 'taxes', label: 'Налоги', Screen: TaxesHistory },
  { id: 'analytics', label: 'Аналитика', Screen: AnalyticsHistory },
] as const;

export default function HistoryScreen() {
  const [section, setSection] = useState<(typeof sections)[number]>(sections[0]);
  const SectionScreen = section.Screen;

  return (
    <SectionScreen navigation={
      <>
        <Pressable
          style={styles.back}
          accessibilityRole="button"
          accessibilityLabel="Назад в «Мой банк»"
          onPress={() => router.canGoBack() ? router.back() : router.replace('/')}
        >
          <Ionicons name="chevron-back" size={18} color={colors.petalRouge} />
          <Text style={styles.backText}>Мой банк</Text>
        </Pressable>
        <OutlineTitle solid="История" outline="счёта" />
        <View style={styles.sections} accessibilityRole="tablist">
          {sections.map((item) => {
            const active = section.id === item.id;
            return (
              <Pressable
                key={item.id}
                style={[styles.section, active && styles.active]}
                accessibilityRole="tab"
                accessibilityState={{ selected: active }}
                onPress={() => setSection(item)}
              >
                <Text style={[styles.sectionText, active && styles.activeText]}>{item.label}</Text>
              </Pressable>
            );
          })}
        </View>
      </>
    } />
  );
}

const styles = StyleSheet.create({
  back: { flexDirection: 'row', alignItems: 'center', gap: 5, minHeight: 44, alignSelf: 'flex-start' },
  backText: { ...typography.bodyStrong, color: colors.petalRouge },
  sections: { flexDirection: 'row', flexWrap: 'wrap', gap: 4, padding: 4, borderWidth: 1, borderColor: colors.border, borderRadius: radii.lg, backgroundColor: colors.surface },
  section: { flex: 1, minWidth: 82, minHeight: 44, paddingHorizontal: 8, justifyContent: 'center', alignItems: 'center', borderRadius: radii.pill },
  active: { backgroundColor: colors.primaryButton },
  sectionText: { ...typography.small, color: colors.textMuted, textAlign: 'center' },
  activeText: { color: colors.text },
});
