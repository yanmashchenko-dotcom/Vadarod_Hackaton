import { StyleSheet, Text, View } from 'react-native';
import Svg, { Text as SvgText } from 'react-native-svg';

import { colors, fonts } from '../theme';

interface Props {
  solid: string;
  outline?: string;
  size?: number;
}

/** Заголовок КАПСОМ, акцентное слово — контурное (прозрачная заливка, розовая обводка), как «ПРИЗОВОЙ ФОНД». */
export function OutlineTitle({ solid, outline, size = 28 }: Props) {
  const word = outline?.toUpperCase();
  const width = word ? Math.ceil(word.length * size * 0.74) + 6 : 0;
  return (
    <View style={styles.row} accessible accessibilityRole="header" accessibilityLabel={`${solid} ${outline ?? ''}`.trim()}>
      <Text style={[styles.solid, { fontSize: size, lineHeight: size * 1.1 }]}>{solid.toUpperCase()}</Text>
      {word ? (
        <Svg width={width} height={size * 1.15}>
          <SvgText
            x={2}
            y={size * 0.93}
            fontFamily={fonts.extrabold}
            fontSize={size}
            fill="none"
            stroke={colors.petalRouge}
            strokeWidth={1.1}
            letterSpacing={-0.3}
          >
            {word}
          </SvgText>
        </Svg>
      ) : null}
    </View>
  );
}

const styles = StyleSheet.create({
  row: { flexDirection: 'row', alignItems: 'center', flexWrap: 'wrap', columnGap: 10 },
  solid: { fontFamily: fonts.extrabold, color: colors.text, letterSpacing: -0.5 },
});
