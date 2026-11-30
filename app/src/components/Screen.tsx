import type { ReactNode } from 'react';
import { RefreshControl, ScrollView, StyleSheet, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { useLayout } from '../lib/useLayout';
import { spacing } from '../theme';
import { GlowBackground } from './GlowBackground';

interface Props {
  children: ReactNode;
  scroll?: boolean;
  refreshing?: boolean;
  onRefresh?: () => void;
  maxWidth?: number;
}

/** Общая обёртка экрана: фон со световыми лентами, безопасные отступы, центральная колонка на широком экране. */
export function Screen({ children, scroll = true, refreshing = false, onRefresh, maxWidth = 860 }: Props) {
  const insets = useSafeAreaInsets();
  const { wide } = useLayout();
  const padTop = wide ? spacing.md : insets.top + spacing.md;
  return (
    <View style={styles.root}>
      <GlowBackground intensity={0.7} />
      {scroll ? (
        <ScrollView
          contentContainerStyle={[styles.content, { paddingTop: padTop, maxWidth }]}
          refreshControl={onRefresh ? <RefreshControl refreshing={refreshing} onRefresh={onRefresh} tintColor="#FF7099" /> : undefined}
        >
          {children}
        </ScrollView>
      ) : (
        <View style={[styles.content, { flex: 1, paddingTop: padTop, maxWidth }]}>{children}</View>
      )}
    </View>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1 },
  content: { width: '100%', alignSelf: 'center', paddingHorizontal: spacing.md, paddingBottom: spacing.xl, gap: spacing.md },
});
