import { StyleSheet, Text, View } from 'react-native';

import { greeting } from '../lib/format';
import { colors, fonts } from '../theme';
import { StarLogo } from './StarLogo';

/** Пустой экран чата: знак RISK и приветствие по времени суток (как в макете). */
export function Greeting({ name }: { name: string }) {
  return (
    <View style={styles.wrap}>
      <View style={styles.mark}>
        <StarLogo size={54} risk />
      </View>
      <Text style={styles.text} accessibilityRole="header">{greeting(name)}</Text>
      <Text style={styles.sub}>Я помогу с платежами, операциями и налогами ИП</Text>
    </View>
  );
}

const styles = StyleSheet.create({
  wrap: { alignItems: 'center', gap: 14, paddingHorizontal: 24 },
  mark: { opacity: 0.58 },
  text: { fontFamily: fonts.bold, fontSize: 26, color: colors.text, textAlign: 'center', letterSpacing: -0.3 },
  sub: { fontFamily: fonts.medium, fontSize: 14, color: colors.textMuted, textAlign: 'center' },
});
