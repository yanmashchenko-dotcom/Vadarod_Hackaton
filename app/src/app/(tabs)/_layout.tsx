import { Ionicons } from '@expo/vector-icons';
import { Tabs } from 'expo-router';

import { colors, fonts } from '../../theme';

export default function TabsLayout() {
  return (
    <Tabs
      screenOptions={{
        headerShown: false,
        sceneStyle: { backgroundColor: colors.bg },
        tabBarStyle: { backgroundColor: colors.bgDeep, borderTopColor: colors.border },
        tabBarActiveTintColor: colors.petalRouge,
        tabBarInactiveTintColor: colors.textFaint,
        tabBarLabelStyle: { fontFamily: fonts.semibold, fontSize: 11 },
      }}
    >
      <Tabs.Screen name="index" options={{ title: 'Чат', tabBarIcon: ({ color, size }) => <Ionicons name="chatbubble-ellipses-outline" color={color as string} size={size} /> }} />
      <Tabs.Screen name="operations" options={{ title: 'Операции', tabBarIcon: ({ color, size }) => <Ionicons name="swap-vertical-outline" color={color as string} size={size} /> }} />
      <Tabs.Screen name="taxes" options={{ title: 'Налоги', tabBarIcon: ({ color, size }) => <Ionicons name="calculator-outline" color={color as string} size={size} /> }} />
      <Tabs.Screen name="journal" options={{ title: 'Журнал', tabBarIcon: ({ color, size }) => <Ionicons name="document-text-outline" color={color as string} size={size} /> }} />
    </Tabs>
  );
}
