import { StyleSheet, Text, View } from 'react-native';

import { colors, fonts, typography } from '../theme';
import { Button } from './Button';
import { StarLogo } from './StarLogo';

export function LoadingState({ label = 'Загружаю…' }: { label?: string }) {
  return (
    <View style={styles.center} accessibilityRole="progressbar" accessibilityLabel={label}>
      <StarLogo size={36} pulse />
      <Text style={styles.muted}>{label}</Text>
    </View>
  );
}

export function ErrorState({ message, onRetry }: { message: string; onRetry?: () => void }) {
  return (
    <View style={styles.error} accessibilityRole="alert">
      <Text style={styles.errorTitle}>Что-то пошло не так</Text>
      <Text style={[typography.body, { color: colors.text }]}>{message}</Text>
      {onRetry && <Button label="Повторить" variant="danger" icon="refresh" onPress={onRetry} style={{ alignSelf: 'flex-start' }} />}
    </View>
  );
}

export function EmptyState({ title, hint }: { title: string; hint?: string }) {
  return (
    <View style={styles.center}>
      <StarLogo size={28} />
      <Text style={[typography.bodyStrong, { color: colors.text }]}>{title}</Text>
      {hint ? <Text style={[styles.muted, { textAlign: 'center' }]}>{hint}</Text> : null}
    </View>
  );
}

const styles = StyleSheet.create({
  center: { alignItems: 'center', justifyContent: 'center', gap: 12, padding: 32 },
  muted: { ...typography.small, color: colors.textMuted },
  error: {
    gap: 10, padding: 16, borderRadius: 16, borderWidth: 1, borderColor: colors.danger,
    backgroundColor: 'rgba(255, 62, 65, 0.08)',
  },
  errorTitle: { fontFamily: fonts.bold, fontSize: 15, color: colors.danger },
});
