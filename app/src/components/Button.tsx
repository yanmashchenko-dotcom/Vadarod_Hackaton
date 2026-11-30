import { Ionicons } from '@expo/vector-icons';
import { ActivityIndicator, Platform, Pressable, StyleSheet, Text, View, type StyleProp, type ViewStyle } from 'react-native';

import { colors, fonts, radii } from '../theme';

type Variant = 'primary' | 'secondary' | 'danger';

interface Props {
  label: string;
  onPress?: () => void;
  variant?: Variant;
  icon?: keyof typeof Ionicons.glyphMap;
  loading?: boolean;
  disabled?: boolean;
  style?: StyleProp<ViewStyle>;
  accessibilityHint?: string;
}

/** Кнопка-пилюля как на сайте: основная — малиновая со свечением, вторичная — тёмная с рамкой, danger — контурная красная. */
export function Button({ label, onPress, variant = 'primary', icon, loading, disabled, style, accessibilityHint }: Props) {
  const off = disabled || loading;
  const fg = variant === 'danger' ? colors.danger : colors.text;
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={label}
      accessibilityHint={accessibilityHint}
      accessibilityState={{ disabled: !!off, busy: !!loading }}
      disabled={off}
      onPress={onPress}
      style={(state) => {
        const { pressed, hovered, focused } = state as typeof state & { hovered?: boolean; focused?: boolean };
        return [
          styles.base,
          styles[variant],
          hovered && styles[`${variant}Hover` as const],
          pressed && { transform: [{ scale: 0.98 }], opacity: 0.92 },
          focused && styles.focus,
          off && { opacity: 0.55 },
          style,
        ];
      }}
    >
      <View style={styles.row}>
        {loading ? <ActivityIndicator color={fg} size="small" /> : icon ? <Ionicons name={icon} size={18} color={fg} /> : null}
        <Text style={[styles.label, { color: fg }]}>{label}</Text>
      </View>
    </Pressable>
  );
}

const glow = Platform.select<ViewStyle>({
  web: { boxShadow: `0 0 24px rgba(223, 54, 124, 0.45)` } as ViewStyle,
  default: { shadowColor: colors.rosePunch, shadowOpacity: 0.55, shadowRadius: 16, shadowOffset: { width: 0, height: 4 }, elevation: 8 },
});

const styles = StyleSheet.create({
  base: { minHeight: 48, paddingHorizontal: 22, borderRadius: radii.pill, alignItems: 'center', justifyContent: 'center', borderWidth: 1 },
  row: { flexDirection: 'row', alignItems: 'center', gap: 8 },
  label: { fontFamily: fonts.bold, fontSize: 15 },
  primary: { backgroundColor: colors.primaryButton, borderColor: colors.primaryButton, ...glow },
  primaryHover: { backgroundColor: colors.rosePunch },
  secondary: { backgroundColor: 'rgba(30, 21, 32, 0.9)', borderColor: 'rgba(255,255,255,0.18)' },
  secondaryHover: { borderColor: colors.petalRouge },
  danger: { backgroundColor: 'transparent', borderColor: colors.danger },
  dangerHover: { backgroundColor: 'rgba(255, 62, 65, 0.1)' },
  focus: { outlineColor: colors.petalRouge, outlineWidth: 2, outlineStyle: 'solid', outlineOffset: 2 } as ViewStyle,
});
