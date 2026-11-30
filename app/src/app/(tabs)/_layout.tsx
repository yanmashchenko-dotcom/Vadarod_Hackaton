import { Tabs } from 'expo-router';

import { TabBar } from '../../components/TabBar';
import { useLayout } from '../../lib/useLayout';
import { colors } from '../../theme';

export default function TabsLayout() {
  const { wide } = useLayout();
  return (
    <Tabs
      tabBar={(props) => <TabBar {...props} />}
      screenOptions={{
        headerShown: false,
        sceneStyle: { backgroundColor: colors.bg },
        tabBarPosition: wide ? 'top' : 'bottom',
      }}
    >
      <Tabs.Screen name="index" options={{ title: 'Чат' }} />
      <Tabs.Screen name="operations" options={{ title: 'Операции' }} />
      <Tabs.Screen name="taxes" options={{ title: 'Налоги' }} />
      <Tabs.Screen name="journal" options={{ title: 'Журнал' }} />
    </Tabs>
  );
}
