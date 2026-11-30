import { StyleSheet, Text, View } from 'react-native';

import { colors, fonts } from '../theme';

interface Props {
  value: number; // 0..1
  segments?: number;
  label?: string;
  valueLabel?: string;
  tone?: 'accent' | 'danger';
}

/** Сегментированная полоска из квадратиков (как «43 / 100» на сайте). */
export function SegmentBar({ value, segments = 24, label, valueLabel, tone = 'accent' }: Props) {
  const v = Math.max(0, Math.min(1, value));
  const filled = Math.round(v * segments);
  const color = tone === 'danger' ? colors.danger : colors.petalRouge;
  return (
    <View
      accessible
      accessibilityRole="progressbar"
      accessibilityLabel={label}
      accessibilityValue={{ min: 0, max: 100, now: Math.round(v * 100), text: valueLabel }}
    >
      {(label || valueLabel) && (
        <View style={styles.head}>
          {label ? <Text style={styles.label}>{label}</Text> : <View />}
          {valueLabel ? <Text style={styles.value}>{valueLabel}</Text> : null}
        </View>
      )}
      <View style={styles.row}>
        {Array.from({ length: segments }, (_, i) => (
          <View key={i} style={[styles.cell, { backgroundColor: i < filled ? color : colors.segmentEmpty }]} />
        ))}
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  head: { flexDirection: 'row', justifyContent: 'space-between', marginBottom: 8 },
  label: { fontFamily: fonts.medium, fontSize: 13, color: colors.textMuted },
  value: { fontFamily: fonts.bold, fontSize: 13, color: colors.text },
  row: { flexDirection: 'row', gap: 3 },
  cell: { flex: 1, height: 7, borderRadius: 1.5, maxWidth: 12 },
});
