import { StyleSheet, Text, View } from 'react-native';

import { colors, typography } from '../../theme';

export default function Screen() {
  return (
    <View style={styles.root}>
      <Text style={styles.title}>Операции</Text>
    </View>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1, alignItems: 'center', justifyContent: 'center', backgroundColor: colors.bg },
  title: { ...typography.title, color: colors.text },
});
