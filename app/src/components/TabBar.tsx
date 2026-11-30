import { Ionicons } from '@expo/vector-icons';
import { Tabs } from 'expo-router';
import type { ComponentProps } from 'react';
import { Platform, Pressable, StyleSheet, Text, View, type ViewStyle } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { useLayout } from '../lib/useLayout';
import { colors, fonts, radii, typography } from '../theme';
import { StarLogo } from './StarLogo';

type IconName = keyof typeof Ionicons.glyphMap;
export type BottomTabBarProps = Parameters<NonNullable<ComponentProps<typeof Tabs>['tabBar']>>[0];

export const TABS: Record<string, { title: string; icon: IconName; iconActive: IconName }> = {
  index: { title: 'Чат', icon: 'chatbubble-ellipses-outline', iconActive: 'chatbubble-ellipses' },
  operations: { title: 'Операции', icon: 'swap-vertical-outline', iconActive: 'swap-vertical' },
  taxes: { title: 'Налоги', icon: 'calculator-outline', iconActive: 'calculator' },
  journal: { title: 'Журнал', icon: 'document-text-outline', iconActive: 'document-text' },
};

/**
 * Мобильная раскладка — нижняя панель из 4 иконок (как в макете).
 * Широкая (веб/планшет) — верхняя стеклянная навигация-пилюля, активный пункт залит малиновым со свечением.
 */
export function TabBar({ state, navigateToTab }: BottomTabBarProps) {
  const { wide } = useLayout();
  const insets = useSafeAreaInsets();

  const items = state.routes.map((route, index) => {
    const focused = state.index === index;
    const meta = TABS[route.name] ?? { title: route.name, icon: 'ellipse-outline', iconActive: 'ellipse' };
    const onPress = () => {
      if (!focused) navigateToTab(route.key);
    };
    return { route, focused, meta, onPress };
  });

  if (wide) {
    return (
      <View style={[styles.top, { paddingTop: insets.top + 14 }]}>
        <View style={styles.brand}>
          <StarLogo size={22} />
          <Text style={styles.brandText}>VADAROD</Text>
          <Text style={styles.brandSub}>AI · БИЗНЕС-БАНК ИП</Text>
        </View>
        <View style={styles.pillNav} accessibilityRole="tablist">
          {items.map(({ route, focused, meta, onPress }) => (
            <Pressable
              key={route.key}
              onPress={onPress}
              accessibilityRole="tab"
              accessibilityState={{ selected: focused }}
              accessibilityLabel={meta.title}
              style={(st) => {
                const { hovered, focused: kb } = st as typeof st & { hovered?: boolean; focused?: boolean };
                return [styles.pillItem, focused && styles.pillActive, hovered && !focused && { backgroundColor: 'rgba(255,255,255,0.05)' }, kb && styles.focus];
              }}
            >
              <Text style={[styles.pillText, focused && { color: colors.text }]}>{meta.title}</Text>
            </Pressable>
          ))}
        </View>
        <View style={styles.brandSpacer} />
      </View>
    );
  }

  return (
    <View style={[styles.bottom, { paddingBottom: Math.max(insets.bottom, 10) }]} accessibilityRole="tablist">
      {items.map(({ route, focused, meta, onPress }) => (
        <Pressable
          key={route.key}
          onPress={onPress}
          accessibilityRole="tab"
          accessibilityState={{ selected: focused }}
          accessibilityLabel={meta.title}
          style={styles.bottomItem}
          hitSlop={6}
        >
          <View style={[styles.iconWrap, focused && styles.iconWrapActive]}>
            <Ionicons name={focused ? meta.iconActive : meta.icon} size={22} color={focused ? colors.petalRouge : colors.textFaint} />
          </View>
          <Text style={[styles.bottomLabel, focused && { color: colors.petalRouge }]}>{meta.title}</Text>
        </Pressable>
      ))}
    </View>
  );
}

const glow = Platform.select<ViewStyle>({
  web: { boxShadow: '0 0 22px rgba(223, 54, 124, 0.55)' } as ViewStyle,
  default: { shadowColor: colors.rosePunch, shadowOpacity: 0.6, shadowRadius: 12, shadowOffset: { width: 0, height: 0 }, elevation: 6 },
});

const styles = StyleSheet.create({
  bottom: {
    flexDirection: 'row', justifyContent: 'space-around', paddingTop: 8, backgroundColor: 'rgba(14, 11, 18, 0.96)',
    borderTopWidth: 1, borderTopColor: colors.border,
  },
  bottomItem: { alignItems: 'center', gap: 2, minWidth: 64 },
  iconWrap: { width: 48, height: 30, borderRadius: radii.pill, alignItems: 'center', justifyContent: 'center' },
  iconWrapActive: { backgroundColor: 'rgba(223, 54, 124, 0.16)' },
  bottomLabel: { fontFamily: fonts.semibold, fontSize: 11, color: colors.textFaint },
  top: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', paddingHorizontal: 28, paddingBottom: 14, zIndex: 10 },
  brand: { flexDirection: 'row', alignItems: 'center', gap: 10, flex: 1 },
  brandText: { fontFamily: fonts.extrabold, fontSize: 20, color: colors.text, letterSpacing: -0.3 },
  brandSub: { ...typography.label, fontSize: 9, color: colors.textMuted },
  brandSpacer: { flex: 1 },
  pillNav: {
    flexDirection: 'row', gap: 4, padding: 5, borderRadius: radii.pill, borderWidth: 1, borderColor: 'rgba(255,255,255,0.14)',
    backgroundColor: 'rgba(32, 19, 31, 0.55)',
  },
  pillItem: { paddingHorizontal: 18, paddingVertical: 9, borderRadius: radii.pill },
  pillActive: { backgroundColor: colors.primaryButton, ...glow },
  pillText: { fontFamily: fonts.semibold, fontSize: 14, color: colors.textMuted },
  focus: { outlineColor: colors.petalRouge, outlineWidth: 2, outlineStyle: 'solid' } as ViewStyle,
});
