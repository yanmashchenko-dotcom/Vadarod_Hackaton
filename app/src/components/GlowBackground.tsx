import { LinearGradient } from 'expo-linear-gradient';
import { memo, useMemo } from 'react';
import { StyleSheet, useWindowDimensions, View } from 'react-native';
import Svg, { Circle, Defs, LinearGradient as SvgGradient, Path, Stop } from 'react-native-svg';

import { colors } from '../theme';

/**
 * Фон как на сайте хакатона: тёмный сливовый градиент, «шёлковые» световые ленты (SVG)
 * и мелкие частицы-звёзды. Без картинок — только градиенты и векторы.
 */
function GlowBackgroundImpl({ intensity = 1 }: { intensity?: number }) {
  const { width: w, height: h } = useWindowDimensions();
  const stars = useMemo(() => {
    let seed = 7;
    const rnd = () => ((seed = (seed * 16807) % 2147483647) / 2147483647);
    return Array.from({ length: 36 }, () => ({ x: rnd() * w, y: rnd() * h, r: rnd() * 1.2 + 0.3, o: rnd() * 0.5 + 0.2 }));
  }, [w, h]);

  const ribbon = (y: number, amp: number, phase: number) =>
    `M${-w * 0.1} ${y} C${w * 0.25} ${y - amp + phase} ${w * 0.55} ${y + amp} ${w * 1.1} ${y - amp * 0.6}`;

  return (
    <View style={StyleSheet.absoluteFill} pointerEvents="none">
      <LinearGradient
        colors={[colors.bgPlum, colors.bg, colors.bgDeep]}
        locations={[0, 0.55, 1]}
        start={{ x: 0.2, y: 0 }}
        end={{ x: 0.8, y: 1 }}
        style={StyleSheet.absoluteFill}
      />
      <Svg width={w} height={h} style={StyleSheet.absoluteFill}>
        <Defs>
          <SvgGradient id="rib" x1="0" y1="0" x2="1" y2="0">
            <Stop offset="0" stopColor={colors.rosePunch} stopOpacity={0} />
            <Stop offset="0.35" stopColor={colors.rosePunch} stopOpacity={0.55 * intensity} />
            <Stop offset="0.7" stopColor={colors.petalRouge} stopOpacity={0.35 * intensity} />
            <Stop offset="1" stopColor={colors.vintageBerry} stopOpacity={0} />
          </SvgGradient>
        </Defs>
        {[
          { y: h * 0.12, amp: 40, phase: 0 },
          { y: h * 0.9, amp: 60, phase: 20 },
        ].map((r, i) => (
          <Path key={`g${i}`} d={ribbon(r.y, r.amp, r.phase)} stroke="url(#rib)" strokeWidth={46} strokeOpacity={0.18} fill="none" />
        ))}
        {[
          { y: h * 0.12, amp: 40, phase: 0, sw: 2.2 },
          { y: h * 0.14, amp: 48, phase: 12, sw: 1 },
          { y: h * 0.9, amp: 60, phase: 20, sw: 2.4 },
          { y: h * 0.93, amp: 52, phase: -10, sw: 1.1 },
        ].map((r, i) => (
          <Path key={`l${i}`} d={ribbon(r.y, r.amp, r.phase)} stroke="url(#rib)" strokeWidth={r.sw} fill="none" />
        ))}
        {stars.map((s, i) => (
          <Circle key={i} cx={s.x} cy={s.y} r={s.r} fill="#FFFFFF" opacity={s.o * 0.6} />
        ))}
      </Svg>
    </View>
  );
}

export const GlowBackground = memo(GlowBackgroundImpl);
