import { StyleSheet, Text, View } from 'react-native';

import { colors, fonts, typography } from '../theme';

/** Минимальный рендер ответа агента: абзацы, пункты «• », **жирный**. */
export function RichText({ text, muted = false }: { text: string; muted?: boolean }) {
  const blocks = text.split(/\n{2,}/);
  const color = muted ? colors.textMuted : colors.text;
  return (
    <View style={{ gap: 8 }}>
      {blocks.map((block, bi) => (
        <View key={bi} style={{ gap: 4 }}>
          {block.split('\n').map((line, li) => {
            const bullet = /^\s*(?:[•\-*]|\d+[.)])\s+/.test(line);
            const content = line.replace(/^\s*(?:[•\-*])\s+/, '');
            return (
              <View key={li} style={bullet ? styles.bulletRow : undefined}>
                {bullet && <Text style={[styles.dot, { color: colors.petalRouge }]}>•</Text>}
                <Text style={[typography.body, { color, flex: bullet ? 1 : undefined }]}>{renderBold(content)}</Text>
              </View>
            );
          })}
        </View>
      ))}
    </View>
  );
}

function renderBold(line: string) {
  return line.split(/(\*\*[^*]+\*\*)/g).map((part, i) =>
    part.startsWith('**') && part.endsWith('**') ? (
      <Text key={i} style={{ fontFamily: fonts.bold }}>{part.slice(2, -2)}</Text>
    ) : (
      part
    ),
  );
}

const styles = StyleSheet.create({
  bulletRow: { flexDirection: 'row', gap: 8, paddingLeft: 2 },
  dot: { ...typography.body },
});
