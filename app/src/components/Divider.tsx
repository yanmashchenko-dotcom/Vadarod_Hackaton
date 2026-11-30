import { StyleSheet, View } from 'react-native';
import Svg, { Line } from 'react-native-svg';

import { colors } from '../theme';

/** Тонкая серая линия с розовым отрезком в начале и штриховкой «////» на конце. */
export function Divider() {
  return (
    <View style={styles.row} accessibilityElementsHidden importantForAccessibility="no-hide-descendants">
      <View style={styles.accent} />
      <View style={styles.line} />
      <Svg width={34} height={8}>
        {[0, 1, 2, 3, 4].map((i) => (
          <Line key={i} x1={i * 7 + 2} y1={8} x2={i * 7 + 6} y2={0} stroke={colors.petalRouge} strokeWidth={1.6} />
        ))}
      </Svg>
    </View>
  );
}

const styles = StyleSheet.create({
  row: { flexDirection: 'row', alignItems: 'center', gap: 6, marginVertical: 12 },
  accent: { width: 56, height: 1.5, backgroundColor: colors.petalRouge },
  line: { flex: 1, height: 1, backgroundColor: 'rgba(255,255,255,0.14)' },
});
