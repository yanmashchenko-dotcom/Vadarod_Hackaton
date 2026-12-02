import { Ionicons } from '@expo/vector-icons';
import { LinearGradient } from 'expo-linear-gradient';
import { useState } from 'react';
import { Pressable, StyleSheet, Text, View } from 'react-native';

import { currentStep, splitExplanation, type ChatMessage } from '../lib/steps';
import { colors, radii, typography } from '../theme';
import { AttachmentButton } from './AttachmentButton';
import { AgentSteps } from './AgentSteps';
import { Button } from './Button';
import { DecisionReceiptCard } from './DecisionReceiptCard';
import { RichText } from './RichText';
import { StarLogo } from './StarLogo';

interface Props {
  message: ChatMessage;
  onRetry?: () => void;
}

export function MessageItem({ message, onRetry }: Props) {
  const [showSteps, setShowSteps] = useState(false);

  if (message.role === 'user') {
    return (
      <View style={styles.userRow}>
        <LinearGradient colors={[colors.rosePunch, colors.rosePunchDeep]} start={{ x: 0, y: 0 }} end={{ x: 1, y: 1 }} style={styles.userBubble}>
          <Text style={[typography.body, { color: colors.text }]}>{message.text}</Text>
        </LinearGradient>
      </View>
    );
  }

  const { answer, explanation } = splitExplanation(message.text);
  const streaming = message.status === 'streaming';
  const running = currentStep(message);

  return (
    <View style={styles.assistant}>
      <View style={styles.avatar}><StarLogo size={21} pulse={streaming} risk /></View>
      <View style={styles.assistantBody}>
        {streaming && !answer && (
          <Text style={styles.thinking} accessibilityLiveRegion="polite">
            {running ? `${running.title}…` : 'Агент думает…'}
          </Text>
        )}
        {!!answer && <RichText text={answer} />}
        {!answer && message.status === 'done' && !message.receipt && !message.paymentId && !message.attachment && (
          <Text style={[typography.body, { color: colors.text }]}>Не удалось получить текст ответа. Повтори вопрос.</Text>
        )}
        {message.receipt && <DecisionReceiptCard receipt={message.receipt} />}
        {message.status !== 'streaming' && message.attachment && <AttachmentButton file={message.attachment} />}

        {message.error && (
          <View style={styles.error} accessibilityRole="alert">
            <Ionicons name="alert-circle" size={18} color={colors.danger} />
            <Text style={[typography.small, { color: colors.text, flex: 1 }]}>{message.error.message}</Text>
            {message.error.retryable && onRetry && <Button label="Повторить" variant="danger" onPress={onRetry} style={{ minHeight: 36 }} />}
          </View>
        )}

        {(message.steps.length > 0 || explanation.length > 0) && (
          <Pressable
            onPress={() => setShowSteps((v) => !v)}
            style={styles.stepsToggle}
            accessibilityRole="button"
            accessibilityLabel="Как я это сделал"
            accessibilityState={{ expanded: showSteps }}
          >
            <Ionicons name="git-network-outline" size={14} color={colors.petalRouge} />
            <Text style={styles.stepsToggleText}>Как я это сделал</Text>
            <Ionicons name={showSteps ? 'chevron-up' : 'chevron-down'} size={14} color={colors.petalRouge} />
          </Pressable>
        )}
        {showSteps && (
          <View style={styles.inlineSteps}>
            {explanation.length > 0 && (
                <View style={styles.explain} accessibilityLabel="Что я сделал и почему">
                  <Text style={styles.explainLabel}>ЧТО Я СДЕЛАЛ И ПОЧЕМУ</Text>
                  {explanation.map((line, i) => (
                    <View key={i} style={styles.explainRow}>
                      <View style={styles.explainDot} />
                      <Text style={[typography.small, { color: colors.textMuted, flex: 1 }]}>{line}</Text>
                    </View>
                  ))}
                </View>
              )}
            {message.steps.length > 0 && <AgentSteps steps={message.steps} compact />}
          </View>
        )}
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  userRow: { alignItems: 'flex-end' },
  userBubble: { maxWidth: '85%', paddingHorizontal: 16, paddingVertical: 10, borderRadius: 20, borderBottomRightRadius: 6 },
  assistant: { flexDirection: 'row', gap: 10, alignItems: 'flex-start' },
  avatar: {
    width: 30, height: 30, borderRadius: 15, alignItems: 'center', justifyContent: 'center',
    backgroundColor: 'rgba(76, 53, 73, 0.7)', borderWidth: 1, borderColor: colors.borderStrong, marginTop: 2,
  },
  assistantBody: { flex: 1, gap: 10 },
  thinking: { ...typography.small, color: colors.petalRouge, marginTop: 6 },
  explain: {
    gap: 6, padding: 12, borderRadius: radii.md, backgroundColor: 'rgba(76, 53, 73, 0.35)',
    borderLeftWidth: 2, borderLeftColor: colors.petalRouge,
  },
  explainLabel: { ...typography.label, fontSize: 10, color: colors.petalRouge },
  explainRow: { flexDirection: 'row', gap: 8, alignItems: 'flex-start' },
  explainDot: { width: 4, height: 4, borderRadius: 2, backgroundColor: colors.petalRouge, marginTop: 7 },
  error: {
    flexDirection: 'row', alignItems: 'center', gap: 8, padding: 12, borderRadius: radii.md,
    borderWidth: 1, borderColor: colors.danger, backgroundColor: 'rgba(255, 62, 65, 0.08)',
  },
  stepsToggle: {
    flexDirection: 'row', alignItems: 'center', gap: 6, alignSelf: 'flex-start', paddingHorizontal: 10, paddingVertical: 6,
    borderRadius: radii.pill, borderWidth: 1, borderColor: colors.border,
  },
  stepsToggleText: { ...typography.label, fontSize: 10, color: colors.petalRouge },
  inlineSteps: { gap: 10, padding: 12, borderRadius: radii.md, backgroundColor: 'rgba(14, 11, 18, 0.7)', borderWidth: 1, borderColor: colors.border },
});

