import { StyleSheet, Text, View } from 'react-native';

import { colors, typography } from '../theme';

/** «— НАГРАДЫ»: капс, широкий трекинг, розовый, короткая линия слева. */
export function SectionLabel({ children, color = colors.petalRouge }: { children: string; color?: string }) {
  return (
    <View style={styles.row} accessibilityRole="header">
      <View style={[styles.dash, { backgroundColor: color }]} />
      <Text style={[typography.label, { color }]}>{children}</Text>
    </View>
  );
}

/** «( ОЦЕНКА · 100 БАЛЛОВ )» */
export function BracketLabel({ children }: { children: string }) {
  return <Text style={[typography.label, { color: colors.petalRouge }]}>{`(  ${children}  )`}</Text>;
}

/** Тег-пилюля с тонкой рамкой, капс. */
export function Tag({ label, tone = 'default' }: { label: string; tone?: 'default' | 'accent' | 'danger' | 'success' | 'muted' }) {
  const c = { default: colors.text, accent: colors.petalRouge, danger: colors.danger, success: colors.success, muted: colors.textMuted }[tone];
  return (
    <View style={[styles.tag, { borderColor: tone === 'default' ? colors.border : c }]}>
      <Text style={[styles.tagText, { color: c }]} numberOfLines={1}>{label.toUpperCase()}</Text>
    </View>
  );
}

const styles = StyleSheet.create({
  row: { flexDirection: 'row', alignItems: 'center', gap: 10 },
  dash: { width: 22, height: 1.5 },
  tag: { borderWidth: 1, borderRadius: 999, paddingHorizontal: 10, paddingVertical: 4, alignSelf: 'flex-start' },
  tagText: { ...typography.label, fontSize: 10, letterSpacing: 1.4 },
});
