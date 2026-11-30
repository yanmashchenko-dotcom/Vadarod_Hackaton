import { Ionicons } from '@expo/vector-icons';
import { useState } from 'react';
import { Pressable, StyleSheet, Text, View } from 'react-native';

import type { AgentStep } from '../lib/steps';
import { colors, fonts, radii, typography } from '../theme';

type IconName = keyof typeof Ionicons.glyphMap;

const formatJson = (v: unknown) => {
  try {
    const s = JSON.stringify(v, null, 2);
    return s.length > 1800 ? `${s.slice(0, 1800)}\n…` : s;
  } catch {
    return String(v);
  }
};

/** Один узел цепочки: иконка в круге, соединительная линия с точкой, подпись и раскрываемые детали. */
function StepNode({ step, index, last }: { step: AgentStep; index: number; last: boolean }) {
  const [open, setOpen] = useState(false);
  const tone = step.status === 'error' ? colors.danger : step.status === 'running' ? colors.petalRouge : colors.text;
  const icon = (step.icon in Ionicons.glyphMap ? step.icon : 'construct-outline') as IconName;
  return (
    <View style={styles.node}>
      <View style={styles.rail}>
        <View style={[styles.iconWrap, { borderColor: step.status === 'error' ? colors.danger : colors.borderStrong }]}>
          <Ionicons name={icon} size={16} color={tone} />
        </View>
        {!last && (
          <View style={styles.connector}>
            <View style={styles.line} />
            <View style={styles.dot} />
            <View style={styles.line} />
          </View>
        )}
      </View>
      <Pressable
        style={styles.body}
        onPress={() => setOpen((o) => !o)}
        accessibilityRole="button"
        accessibilityLabel={`Шаг ${index + 1}: ${step.title}. ${step.summary ?? 'выполняется'}`}
        accessibilityHint="Показать параметры и результат"
        accessibilityState={{ expanded: open }}
      >
        <View style={styles.titleRow}>
          <Text style={styles.index}>{String(index + 1).padStart(2, '0')}</Text>
          <Text style={[styles.title, { color: tone }]} numberOfLines={1}>{step.title}</Text>
          <Text style={styles.toolName} numberOfLines={1}>{step.name}</Text>
          <Ionicons name={open ? 'chevron-up' : 'chevron-down'} size={14} color={colors.textFaint} />
        </View>
        <Text style={styles.summary}>
          {step.status === 'running' ? 'Выполняется…' : step.summary}
          {step.durationMs !== undefined && step.status !== 'running' ? `  ·  ${step.durationMs} мс` : ''}
        </Text>
        {open && (
          <View style={styles.details}>
            <Text style={styles.detailLabel}>ПАРАМЕТРЫ</Text>
            <Text style={styles.code} selectable>{formatJson(step.input)}</Text>
            {step.output !== undefined && (
              <>
                <Text style={styles.detailLabel}>РЕЗУЛЬТАТ</Text>
                <Text style={styles.code} selectable>{formatJson(step.output)}</Text>
              </>
            )}
          </View>
        )}
      </Pressable>
    </View>
  );
}

/** Панель «Шаги агента»: цепочка вызовов инструментов (Запрос → инструменты → ответ). */
export function AgentSteps({ steps, compact = false }: { steps: AgentStep[]; compact?: boolean }) {
  if (!steps.length) {
    return <Text style={styles.empty}>Агент ответил без вызова инструментов.</Text>;
  }
  return (
    <View style={[styles.wrap, compact && { paddingTop: 4 }]} accessibilityLabel={`Шаги агента: ${steps.length}`}>
      {steps.map((s, i) => (
        <StepNode key={s.id} step={s} index={i} last={i === steps.length - 1} />
      ))}
    </View>
  );
}

const styles = StyleSheet.create({
  wrap: { gap: 0 },
  node: { flexDirection: 'row', gap: 12 },
  rail: { alignItems: 'center', width: 34 },
  iconWrap: {
    width: 34, height: 34, borderRadius: 17, borderWidth: 1, alignItems: 'center', justifyContent: 'center',
    backgroundColor: 'rgba(76, 53, 73, 0.6)',
  },
  connector: { flex: 1, alignItems: 'center', minHeight: 18 },
  line: { flex: 1, width: 1, backgroundColor: 'rgba(255,112,153,0.35)' },
  dot: { width: 5, height: 5, borderRadius: 3, backgroundColor: colors.text, marginVertical: 2 },
  body: { flex: 1, paddingBottom: 14, borderRadius: radii.sm },
  titleRow: { flexDirection: 'row', alignItems: 'center', gap: 8, minHeight: 34 },
  index: { ...typography.label, color: colors.petalRouge, fontSize: 10 },
  title: { fontFamily: fonts.bold, fontSize: 14, flexShrink: 1 },
  toolName: { fontFamily: fonts.medium, fontSize: 11, color: colors.textFaint, flex: 1 },
  summary: { ...typography.small, color: colors.textMuted, marginTop: -4 },
  details: { marginTop: 8, padding: 10, borderRadius: radii.sm, backgroundColor: colors.bgDeep, borderWidth: 1, borderColor: colors.border, gap: 4 },
  detailLabel: { ...typography.label, fontSize: 9, color: colors.petalRouge, marginTop: 4 },
  code: { fontFamily: fonts.medium, fontSize: 11, lineHeight: 15, color: colors.textMuted },
  empty: { ...typography.small, color: colors.textMuted },
});
