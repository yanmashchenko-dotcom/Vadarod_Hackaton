import { StyleSheet, Text, View } from 'react-native';

import { colors, fonts, typography } from '../theme';

/** Минимальный рендер ответа агента: абзацы, пункты «• » и «1.», **жирный**, `код`. */
export function RichText({ text, muted = false }: { text: string; muted?: boolean }) {
  const blocks = text.split(/\n{2,}/);
  const color = muted ? colors.textMuted : colors.text;
  return (
    <View style={{ gap: 8 }}>
      {blocks.map((block, bi) => (
        <View key={bi} style={{ gap: 4 }}>
          {block.split('\n').map((line, li) => {
            const m = /^\s*(?:([•\-*])|(\d+)[.)])\s+/.exec(line);
            const bullet = !!m;
            const marker = m?.[2] ? `${m[2]}.` : '•';
            const content = m ? line.slice(m[0].length) : line;
            return (
              <View key={li} style={bullet ? styles.bulletRow : undefined}>
                {bullet && <Text style={[styles.dot, { color: colors.petalRouge }]}>{marker}</Text>}
                <Text style={[typography.body, { color, flex: bullet ? 1 : undefined }]}>{renderInline(content)}</Text>
              </View>
            );
          })}
        </View>
      ))}
    </View>
  );
}

export function splitInline(line: string): { kind: 'text' | 'bold' | 'code'; text: string }[] {
  return line
    .split(/(\*\*[^*]+\*\*|`[^`]+`)/g)
    .filter((part) => part !== '')
    .map((part) => {
      if (part.length > 4 && part.startsWith('**') && part.endsWith('**')) return { kind: 'bold', text: part.slice(2, -2) };
      if (part.length > 2 && part.startsWith('`') && part.endsWith('`')) return { kind: 'code', text: part.slice(1, -1) };
      return { kind: 'text', text: part };
    });
}

function renderInline(line: string) {
  return splitInline(line).map((part, i) => {
    if (part.kind === 'bold') return <Text key={i} style={{ fontFamily: fonts.bold }}>{part.text}</Text>;
    if (part.kind === 'code') return <Text key={i} style={styles.code}>{part.text}</Text>;
    return part.text;
  });
}

const styles = StyleSheet.create({
  bulletRow: { flexDirection: 'row', gap: 8, paddingLeft: 2 },
  dot: { ...typography.body, minWidth: 12 },
  code: { fontFamily: fonts.semibold, color: colors.petalRouge, backgroundColor: colors.surfaceRaised },
});
