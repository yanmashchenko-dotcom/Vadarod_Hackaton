import { Ionicons } from '@expo/vector-icons';
import { Tabs } from 'expo-router';
import type { ComponentProps } from 'react';
import { Pressable, StyleSheet, Text, View, type ViewStyle } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { colors, fonts, radii } from '../theme';

type IconName = keyof typeof Ionicons.glyphMap;
type BottomTabBarProps = Parameters<NonNullable<ComponentProps<typeof Tabs>['tabBar']>>[0];

const tabs: Record<string, { title: string; icon: IconName; iconActive: IconName }> = {
  '(bank)': { title: 'Мой банк', icon: 'wallet-outline', iconActive: 'wallet' },
  chat: { title: 'Чат', icon: 'chatbubble-ellipses-outline', iconActive: 'chatbubble-ellipses' },
  journal: { title: 'Журнал', icon: 'document-text-outline', iconActive: 'document-text' },
};

export function TabBar({ state, navigateToTab }: BottomTabBarProps) {
  const insets = useSafeAreaInsets();

  return (
    <View style={[styles.bottom, { paddingBottom: Math.max(insets.bottom, 10) }]}>
      <View style={styles.items} accessibilityRole="tablist">
        {state.routes.map((route, index) => {
          const tab = tabs[route.name];
          if (!tab) return null;
          const selected = state.index === index;
          return (
            <Pressable
              key={route.key}
              onPress={() => { if (!selected) navigateToTab(route.key); }}
              accessibilityRole="tab"
              accessibilityState={{ selected }}
              accessibilityLabel={tab.title}
              style={(state) => [styles.item, (state as typeof state & { focused?: boolean }).focused && styles.focus]}
            >
              <View style={[styles.icon, selected && styles.iconActive]}>
                <Ionicons name={selected ? tab.iconActive : tab.icon} size={22} color={selected ? colors.petalRouge : colors.textMuted} />
              </View>
              <Text style={[styles.label, selected && styles.labelActive]}>{tab.title}</Text>
            </Pressable>
          );
        })}
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  bottom: {
    alignItems: 'center', paddingTop: 6, backgroundColor: 'rgba(14, 11, 18, 0.96)',
    borderTopWidth: 1, borderTopColor: colors.border,
  },
  items: { width: '100%', maxWidth: 460, flexDirection: 'row', paddingHorizontal: 10 },
  item: { flex: 1, minHeight: 48, alignItems: 'center', justifyContent: 'center', gap: 2, borderRadius: radii.md },
  icon: { width: 48, height: 30, borderRadius: radii.pill, alignItems: 'center', justifyContent: 'center' },
  iconActive: { backgroundColor: 'rgba(223, 54, 124, 0.16)' },
  label: { fontFamily: fonts.semibold, fontSize: 11, color: colors.textMuted },
  labelActive: { color: colors.petalRouge },
  focus: { outlineColor: colors.petalRouge, outlineWidth: 2, outlineStyle: 'solid' } as ViewStyle,
});
